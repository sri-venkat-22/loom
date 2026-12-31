"""
Shipping a /project: Launch's second step. The Launch agent prepares the deployment (its
files and document); /project ship [fly] [--pr|--release] ships it:

1. loom checks what's needed: the provider's command and its login (and gh's, for GitHub).
   When something is missing, it says what to install or how to log in, and stops. loom
   never stores, asks for or writes tokens.
2. It runs the local checks: the template's Launch checks, docker build when there's a
   Dockerfile, and the test command.
3. It shows the plan (the provider, app, region, account and GitHub steps) and asks you to
   type the app's name. It never ships on its own under --yes-always or in bypass mode;
   a run with nobody to ask needs --allow-deploy.
4. It deploys, then smoke tests the app: GET /health, then /.
5. With --pr it pushes the loom/launch branch and opens a pull request; with --release it
   tags the commit and makes a GitHub release. With no GitHub remote, it asks before
   making a private repository.
6. It saves the URL in the project's state and in the deployment document, and records
   each thing it did outside the project as a decision of yours.

/project rollback deploys the release before the current one, after the same checks.
"""

import re
from pathlib import Path

from loom import deploy
from loom.deploy import (
    DEFAULT_PROVIDER,
    DeployError,
    environment_names,
    redact_secrets,
    smoke_test,
)
from loom.deploy.github import LAUNCH_BRANCH, GitHub, project_version
from loom.memory import FOUNDER
from loom.orchestrator import TransitionError, now
from loom.phases import PHASES_BY_KEY

LAUNCH = PHASES_BY_KEY["launch"]
# Who did it when nobody was asked
ALLOWED_SOURCE = "loom (--allow-deploy)"
MAX_DEPLOYMENTS = 20


class Ship:
    def __init__(self, orchestrator):
        self.orchestrator = orchestrator
        self.io = orchestrator.io
        self.state = orchestrator.state
        self.root = orchestrator.root
        self.coder = orchestrator.coder

    @property
    def git(self):
        return self.coder.repo.repo if self.coder.repo else None

    # Who may ship

    @property
    def unattended(self):
        """Whether loom answers its own questions: --yes-always, or bypass mode."""
        permissions = getattr(self.coder, "permissions", None)
        bypass = getattr(self.io, "bypass_permissions", False) or (
            permissions is not None and permissions.mode == "bypass"
        )
        return self.io.yes is True or bool(bypass)

    def may_ship(self, what="ship"):
        if self.unattended and not self.orchestrator.settings.get("allow_deploy"):
            self.io.tool_error(
                f"loom doesn't {what} on its own under --yes-always or bypass permissions."
                f" Run /project {what} where you can answer, or allow it with --allow-deploy."
            )
            return False
        return True

    @property
    def source(self):
        return ALLOWED_SOURCE if self.unattended else FOUNDER

    def confirm(self, word, question):
        """Have the founder type word to go ahead. --allow-deploy goes ahead unattended."""
        if self.unattended:
            return True
        answer = self.io.prompt_ask(
            f"{question} Type {word} to go ahead, or anything else to cancel:"
        )
        if answer.strip() != word:
            self.io.tool_output("Cancelled: nothing was shipped.")
            return False
        return True

    def blocked(self, lines):
        self.io.tool_error("loom can't ship yet:")
        for line in lines:
            self.io.tool_error(f"  {line}")
        return False

    def suggested_provider(self):
        """Suggest 'pages' for static stacks, 'render' for backend stacks, else default."""
        stack = self.state.data.get("stack") or {}
        name = (stack.get("name") or "").strip().lower()
        template = (stack.get("template") or "").strip().lower()
        if name in ("static-react", "static-html") or template == "static-react":
            return "pages"
        if (
            name in ("fastapi-react", "node-express-react")
            or template == "fastapi-react"
            or (self.root / "render.yaml").is_file()
        ):
            return "render"
        return DEFAULT_PROVIDER

    def pushed_git_check(self):
        """Require the current HEAD commit to be pushed to a remote before Render deploys."""
        if not self.git:
            return ["Render deploys from GitHub. Initialize a git repo and push first."]
        try:
            remotes = list(self.git.remotes)
        except Exception:
            remotes = []
        if not remotes:
            return [
                "No git remote configured. Push this repo to GitHub before deploying to Render."
            ]
        try:
            head = self.git.head.commit.hexsha
            branch = self.git.active_branch.name
        except Exception:
            return ["Could not determine current git branch/commit to verify it is pushed."]
        # Check if any remote branch ref points to or contains HEAD
        try:
            refs = self.git.git.branch("-r", "--contains", head)
            if refs and refs.strip():
                return []
        except Exception:
            pass
        return [
            f"Commit {head[:7]} on '{branch}' has not been pushed to a remote."
            f" Run `git push origin {branch}` before deploying to Render."
        ]

    def committed_secrets_check(self):
        """Block deploy if tracked repo files look like they contain committed secrets."""
        from loom.deploy.render import scan_tracked_secrets

        return scan_tracked_secrets(self.root, git_repo=self.git)

    def _dirty_lines(self):
        if not self.git:
            return []
        try:
            dirty = self.git.git.status("--porcelain")
        except Exception:
            return []
        return [line for line in (dirty or "").splitlines() if line.strip()]

    def _dirty_paths(self):
        paths = []
        for line in self._dirty_lines():
            # porcelain format: XY <path> or XY <old> -> <new>
            entry = line[3:].strip() if len(line) > 3 else line.strip()
            if " -> " in entry:
                entry = entry.split(" -> ", 1)[1].strip()
            entry = entry.strip('"')
            if entry:
                paths.append(entry)
        return paths

    def _scan_paths_for_secrets(self, rel_paths):
        from loom.deploy.pages import MAX_SCAN_BYTES, SECRET_PATTERNS, is_blocked_path

        problems = []
        for rel_str in rel_paths:
            rel = Path(rel_str)
            blocked = is_blocked_path(rel.parts)
            if blocked:
                problems.append(f"Refusing to commit '{rel.as_posix()}': {blocked}.")
                continue
            full = self.root / rel
            if not full.is_file() or full.is_symlink():
                continue
            try:
                if full.stat().st_size > MAX_SCAN_BYTES:
                    continue
                data = full.read_bytes()
            except OSError:
                continue
            if b"\0" in data[:8000]:
                continue
            text = data.decode("utf-8", errors="ignore")
            for label, pattern in SECRET_PATTERNS:
                if pattern.search(text):
                    problems.append(
                        f"Refusing to commit '{rel.as_posix()}': looks like it contains a {label}."
                    )
        return problems

    def auto_commit_clean_tree(self):
        """Offer to commit safe uncommitted changes before shipping (never commits secrets).

        Returns [] when the tree is clean or committed cleanly, otherwise blocking messages.
        """
        dirty = self.clean_git_check()
        if not dirty:
            return []
        if self.unattended or not self.git:
            return dirty
        rel_paths = self._dirty_paths()
        secret_problems = self._scan_paths_for_secrets(rel_paths)
        if secret_problems:
            return secret_problems
        count = len(self._dirty_lines())
        noun = "change" if count == 1 else "changes"
        if not self.io.confirm_ask(
            f"Working tree has {count} uncommitted {noun}. Commit them now before deploying?",
            default="y",
        ):
            return dirty
        try:
            self.git.git.add("-A")
            self.git.git.commit("-m", "chore: prepare project for deployment")
        except Exception as err:
            safe_err = redact_secrets(str(err))
            return [f"Unable to commit changes automatically: {safe_err}"]
        self.io.tool_output("Committed pending changes for deployment.")
        return self.clean_git_check()

    def ensure_pushed_for_render(self):
        """Ensure HEAD is committed without secrets and pushed to a remote for Render.

        In interactive sessions, offers to create a private GitHub repo (via gh) or push
        the current branch automatically so the user never has to run git push manually.
        """
        unpushed = self.pushed_git_check()
        if not unpushed:
            return []
        # Never push a secret to GitHub
        secrets = self.committed_secrets_check()
        if secrets:
            return secrets
        if self.unattended or not self.git:
            return unpushed
        try:
            remotes = list(self.git.remotes)
        except Exception:
            remotes = []
        if not remotes:
            github = GitHub(self.git, self.root)
            if github.missing():
                return unpushed
            name = re.sub(r"[^A-Za-z0-9._-]+", "-", self.root.name).strip("-") or "project"
            if not self.io.confirm_ask(
                f"No git remote configured. Create private GitHub repo '{name}' and push now?",
                default="n",
                explicit_yes_required=True,
            ):
                return unpushed
            try:
                url = github.create_repo(name)
                self.decide(f"Made the private GitHub repository {name} ({url})")
            except DeployError as err:
                return [redact_secrets(str(err))]
            remote_name = "origin"
        else:
            remote_name = getattr(remotes[0], "name", "origin") or "origin"
        try:
            branch = self.git.active_branch.name
            head_short = self.git.head.commit.hexsha[:7]
        except Exception:
            return unpushed
        if remotes and not self.io.confirm_ask(
            (
                f"Commit {head_short} on '{branch}' isn't pushed to '{remote_name}'."
                " Push it now so Render can deploy it?"
            ),
            default="y",
        ):
            return unpushed
        try:
            self.git.git.push("-u", remote_name, branch)
            self.io.tool_output(f"Pushed '{branch}' to '{remote_name}'.")
        except Exception as err:
            return [f"Unable to push '{branch}' to '{remote_name}': {redact_secrets(str(err))}"]
        return self.pushed_git_check()

    def clean_git_check(self):
        """Require a clean git working tree before static Pages or Render deploys."""
        if not self.git:
            return []
        lines = [line.strip() for line in self._dirty_lines()]
        if lines:
            shown = ", ".join(lines[:8])
            more = f" (+{len(lines) - 8} more)" if len(lines) > 8 else ""
            return [
                "Working tree has uncommitted changes. Commit or stash them before deploying"
                f" (e.g. /commit or git stash): {shown}{more}"
            ]
        return []

    def head_commit(self, full=False):
        if not self.git:
            return None
        try:
            sha = self.git.head.commit.hexsha
            return sha if full else sha[:12]
        except Exception:
            return None

    # /project ship

    def ship(self, provider_name=None, pr=False, release=False):
        """Ship the project. Deploys to provider_name (suggests pages for static stacks,
        otherwise DEFAULT_PROVIDER), then opens a pull request or makes a release. Returns
        whether everything went."""
        if self.state.status(LAUNCH.key) not in ("review", "approved"):
            raise TransitionError(
                "Ship once Launch has prepared the deployment: /project run gets there."
            )
        if pr and release:
            raise TransitionError("Ship with --pr or --release, not both.")
        deploying = provider_name is not None or not (pr or release)
        chosen = provider_name or self.suggested_provider()
        provider = deploy.get_provider(chosen) if deploying else None
        github = GitHub(self.git, self.root) if (pr or release) else None
        if github and not self.git:
            raise TransitionError("GitHub needs the project in a git repo.")

        if not self.may_ship():
            return False
        missing = (provider.missing() if provider else []) + (github.missing() if github else [])
        if missing:
            return self.blocked(missing)
        if provider and provider.name in ("pages", "render"):
            dirty = self.auto_commit_clean_tree()
            if dirty:
                return self.blocked(dirty)
        if provider and provider.name == "render":
            secrets = self.committed_secrets_check()
            if secrets:
                return self.blocked(secrets)
            unpushed = self.ensure_pushed_for_render()
            if unpushed:
                return self.blocked(unpushed)
        plan = provider.plan(self.root) if provider else None
        if plan and plan.problems:
            return self.blocked(plan.problems)
        if provider and provider.name == "render" and hasattr(provider, "check_env_vars"):
            env_problems = provider.check_env_vars(self.root)
            if env_problems:
                return self.blocked(env_problems)

        if not self.local_checks(plan, provider=provider):
            return False
        if provider and hasattr(provider, "precheck_output"):
            out_problems = provider.precheck_output(self.root)
            if out_problems:
                return self.blocked(out_problems)
        self.show_plan(provider, plan, github, pr, release)
        word = plan.app if plan else (LAUNCH_BRANCH if pr else "release")
        if not self.confirm(word, "Ship it?"):
            return False

        record = dict(
            time=now(),
            source=self.source,
            commit=self.head_commit(full=bool(provider and provider.name == "render")),
        )
        if provider and not self.deploy(provider, plan, record):
            return False
        if github and not self.github(github, pr, release, record):
            self.save(record)
            return False
        self.save(record)
        return record.get("healthy", True)

    def show_plan(self, provider, plan, github, pr, release):
        self.io.tool_output("The plan:", bold=True)
        if provider:
            account = provider.whoami()
            region = f", region {plan.region}" if plan.region else ""
            self.io.tool_output(
                f"  Deploy to {provider.title} as {plan.app}{region}, from {plan.config},"
                f" as {account}."
            )
            names = environment_names(provider)
            if names:
                self.io.tool_output(f"  {provider.cli} also reads {', '.join(names)}.")
        if github:
            remote = github.remote() or "a new private repository"
            if pr:
                self.io.tool_output(f"  Push {LAUNCH_BRANCH} to {remote} and open a pull request.")
            if release:
                self.io.tool_output(f"  Tag {self.tag()} and make a GitHub release of it.")

    # The local checks

    def local_checks(self, plan, provider=None):
        """The template's Launch checks, provider build commands, docker build, and the
        test command. Returns whether they all pass."""
        orchestrator = self.orchestrator
        template = orchestrator.template
        commands = []
        if template and template.checks_for("launch") and orchestrator.checks_allowed(template):
            commands += template.checks_for("launch")
        if provider and hasattr(provider, "build_commands"):
            for cmd in provider.build_commands(self.root):
                if cmd not in commands:
                    commands.append(cmd)
        if (self.root / "Dockerfile").is_file() and not any("docker build" in c for c in commands):
            if deploy.find_cli("docker"):
                commands.append(f"docker build -t {(plan.app if plan else None) or 'app'} .")
            else:
                self.io.tool_output(
                    "Docker isn't installed, so loom can't check that the image builds."
                )
        self.io.tool_output("Local checks before shipping:", bold=True)
        failed = []
        for command in commands:
            passed, _ = orchestrator.run_tests(command)
            if not passed:
                failed.append(command)
        if orchestrator.test_command():
            passed, _ = orchestrator.run_tests()
            if not passed:
                failed.append(orchestrator.test_command())
        if failed:
            self.io.tool_error(
                f"loom won't ship: {', '.join(failed)} didn't pass. Fix them, then /project"
                " ship again."
            )
            return False
        return True

    # Deploying

    def deploy(self, provider, plan, record):
        self.io.tool_output(f"Deploying to {provider.title}…", bold=True)
        record.update(
            provider=provider.name, title=provider.title, app=plan.app, region=plan.region
        )
        try:
            if provider.name == "render":
                url = provider.deploy(self.root, commit=record.get("commit"))
            else:
                url = provider.deploy(self.root)
        except DeployError as err:
            safe_err = redact_secrets(str(err), provider.env_vars)
            self.io.tool_error(safe_err)
            self.decide(
                f"Tried to deploy to {provider.title} as {plan.app}, which failed: {safe_err}"
            )
            return False
        record["url"] = url
        dep_id = getattr(provider, "last_deployment_id", None)
        if dep_id:
            record["deployment_id"] = dep_id
        if provider.name == "render":
            health_path = getattr(provider, "health_path", "/api/health")
            paths = tuple(dict.fromkeys([health_path, "/health", "/"]))
            healthy, smoke = smoke_test(url, paths=paths, check_assets=True, require_body=True)
        elif provider.name == "pages":
            healthy, smoke = smoke_test(url, paths=("/",), check_assets=True, require_body=True)
        else:
            healthy, smoke = smoke_test(url)
        record.update(healthy=healthy, smoke=smoke, status=provider.status(url))
        self.decide(f"Deployed to {provider.title} as {plan.app} at {url}")
        if healthy:
            self.io.tool_output(f"Shipped: {url} ({smoke}).", bold=True)
            self.io.tool_output(f"Live URL: {url}")
        else:
            if hasattr(provider, "recent_logs"):
                logs = provider.recent_logs(dep_id)
                if logs:
                    self.io.tool_error(f"Recent logs:\n{logs}")
            self.io.tool_error(
                f"Deployed to {url}, but the smoke test failed: {smoke}. Look at the app's"
                f" logs ({provider.logs_hint}), and go back to the release before with /project"
                " rollback."
            )
        return True

    # GitHub

    def tag(self):
        return f"v{project_version(self.root) or '0.1.0'}"

    def github(self, github, pr, release, record):
        if not github.remote():
            name = re.sub(r"[^A-Za-z0-9._-]+", "-", self.root.name).strip("-") or "project"
            if not self.io.confirm_ask(
                (
                    f"The project has no GitHub remote. Make the private repository {name} on"
                    " GitHub with gh?"
                ),
                default="n",
                explicit_yes_required=True,
            ):
                self.io.tool_output("No repository was made; add a remote, then ship again.")
                return False
            try:
                url = github.create_repo(name)
            except DeployError as err:
                self.io.tool_error(str(err))
                return False
            record["repo"] = url
            self.decide(f"Made the private GitHub repository {name} ({url})")
        title = f"Launch: {self.state.idea.splitlines()[0][:70]}"
        try:
            if pr:
                record["pr"] = github.open_pr(title, self.summary(record))
                self.decide(f"Pushed {LAUNCH_BRANCH} and opened the pull request {record['pr']}")
                self.io.tool_output(f"Pull request: {record['pr']}", bold=True)
            if release:
                tag = self.tag()
                notes = self.root / LAUNCH.document
                record["release"] = github.release(tag, title, notes if notes.is_file() else None)
                record["tag"] = tag
                self.decide(f"Tagged {tag} and made the GitHub release {record['release']}")
                self.io.tool_output(f"Release: {record['release']}", bold=True)
        except DeployError as err:
            self.io.tool_error(str(err))
            return False
        return True

    def summary(self, record):
        lines = ["Shipped with loom's /project ship.", ""]
        if record.get("url"):
            lines.append(f"Deployed to {record['title']} at {record['url']}.")
        lines.append(f"See {LAUNCH.document} for how to deploy, configure and roll back.")
        return "\n".join(lines)

    # Recording it

    def decide(self, text):
        self.orchestrator.decide(LAUNCH, "decision", text, source=self.source)

    def save(self, record):
        """Keep the deployment in the project's state and its deployment document."""
        self.state.data["deployment"] = record
        history = self.state.data.setdefault("deployments", [])
        history.append(record)
        del history[:-MAX_DEPLOYMENTS]
        self.state.log(LAUNCH.key, "shipped", record.get("url") or record.get("pr") or "")
        self.state.save()
        self.write_down(self.describe(record))

    def describe(self, record):
        """The deployment, as a line of the deployment document's Shipped section."""
        parts = []
        if record.get("url"):
            region = f", region {record['region']}" if record.get("region") else ""
            meta = []
            if record.get("deployment_id"):
                meta.append(f"id `{record['deployment_id']}`")
            if record.get("commit"):
                meta.append(f"commit `{record['commit'][:7]}`")
            extra = f"; {', '.join(meta)}" if meta else ""
            smoke = "passed" if record.get("healthy") else "failed"
            parts.append(
                f"deployed to {record['title']} as `{record['app']}`{region}, at"
                f" {record['url']}{extra}; smoke test {smoke} ({record.get('smoke')})"
            )
        if record.get("pr"):
            parts.append(f"pull request {record['pr']}")
        if record.get("release"):
            parts.append(f"release {record.get('tag')}: {record['release']}")
        return f"- **{record['time']}**: " + "; ".join(parts) + "."

    def write_down(self, line):
        """Add line to the deployment document's Shipped section, and commit it."""
        path = self.root / LAUNCH.document
        text = path.read_bytes().decode("utf-8", errors="replace") if path.is_file() else ""
        text = text.replace("\r\n", "\n").rstrip("\n")
        if "\n## Shipped\n" not in f"\n{text}\n":
            text += "\n\n## Shipped\n"
        text += f"\n{line}\n"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode("utf-8"))
        self.orchestrator.remember_document(LAUNCH)
        self.orchestrator.commit(path, "Record the launch in the deployment document")

    # /project rollback

    def rollback(self):
        """Go back to the release before the current deployment. Returns whether it did."""
        record = self.state.data.get("deployment")
        if not record or not record.get("provider"):
            raise TransitionError("Nothing has been deployed yet: /project ship deploys it.")
        provider = deploy.get_provider(record["provider"], app=record.get("app"))
        if not self.may_ship("rollback"):
            return False
        missing = provider.missing()
        if missing:
            return self.blocked(missing)
        self.io.tool_output(
            (
                f"Roll back {provider.title} app {record['app']} to its release before the current"
                " one."
            ),
            bold=True,
        )
        if not self.confirm(record["app"], "Roll back?"):
            return False
        try:
            if provider.name == "render":
                what = provider.rollback(
                    self.root,
                    current_id=record.get("deployment_id"),
                    current_commit=record.get("commit"),
                    history=self.state.data.get("deployments") or [],
                )
            else:
                what = provider.rollback(self.root)
        except DeployError as err:
            self.io.tool_error(redact_secrets(str(err), provider.env_vars))
            return False
        if record.get("url"):
            if provider.name == "render":
                health_path = getattr(provider, "health_path", "/api/health")
                paths = tuple(dict.fromkeys([health_path, "/health", "/"]))
                healthy, smoke = smoke_test(
                    record["url"], paths=paths, check_assets=True, require_body=True
                )
            else:
                healthy, smoke = smoke_test(record["url"])
        else:
            healthy, smoke = (None, "")
        self.decide(f"Rolled back {provider.title} app {record['app']} to {what}")
        record.update(rolled_back=now(), rolled_back_to=what, healthy=healthy, smoke=smoke)
        self.state.log(LAUNCH.key, "rolled back", what)
        self.state.save()
        self.write_down(
            f"- **{record['rolled_back']}**: rolled back to {what}; smoke test {smoke}."
        )
        self.io.tool_output(f"Rolled back to {what}.", bold=True)
        return True


def parse_ship(args):
    """(provider name or None, pr, release) from /project ship's arguments."""
    provider, pr, release = None, False, False
    for word in args.split():
        if word == "--pr":
            pr = True
        elif word == "--release":
            release = True
        elif word.lower() in deploy.PROVIDERS and not provider:
            provider = word.lower()
        else:
            raise TransitionError(
                f"Unexpected {word!r}: /project ship [{'|'.join(deploy.PROVIDERS)}]"
                " [--pr|--release]"
            )
    return provider, pr, release
