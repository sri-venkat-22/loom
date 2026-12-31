"""Cloudflare Pages static deployment, through a pinned Wrangler CLI version."""

import json
import os
import re
from pathlib import Path

from . import DeployError, Plan, Provider, find_cli, redact_secrets, run_cli

WRANGLER_VERSION = "3.114.17"
CONFIG = "wrangler.toml"
TOKEN_ENV = "CLOUDFLARE_API_TOKEN"
ACCOUNT_ENV = "CLOUDFLARE_ACCOUNT_ID"

DIST_CANDIDATES = ("dist", "build", "out", "web/dist")
URL_RE = re.compile(r"https://[^\s'\"<>]+\.pages\.dev[^\s'\"<>]*", re.IGNORECASE)
SUBDOMAIN_URL_RE = re.compile(r"^https://(?:[^./]+\.)?([^./]+)\.pages\.dev(?:/.*)?$", re.IGNORECASE)
GENERIC_APP_NAMES = frozenset(
    {"app", "site", "web", "frontend", "client", "my-app", "vite-project"}
)
UUID_RE = re.compile(
    r"\b([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})\b",
    re.IGNORECASE,
)
PROJECT_SLUG_RE = re.compile(r"[^a-z0-9-]+")
ERROR_LINES = 15
MAX_SCAN_BYTES = 2_000_000

# Forbidden files/folders inside the static upload directory
BLOCKED_NAMES = (".git", "credentials.json")
BLOCKED_PREFIXES = (".env", ".loom", "id_rsa", "id_ed25519")
BLOCKED_SUFFIXES = (".pem", ".key", ".p12", ".pfx")

# Secret-looking patterns scanned inside text build outputs (never echoes matched text)
SECRET_PATTERNS = (
    ("Anthropic API key", re.compile(r"\bsk-ant-[A-Za-z0-9_-]{20,}")),
    ("OpenAI API key", re.compile(r"\bsk-(?:proj-)?[A-Za-z0-9_-]{20,}")),
    ("GitHub token", re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}")),
    ("GitHub fine-grained token", re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}")),
    ("AWS access key ID", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("Google API key", re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b")),
    ("Private key block", re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----")),
    ("Bearer token literal", re.compile(r"\bBearer\s+[A-Za-z0-9._-]{32,}")),
)

SECRET_ENV_SCAN_RE = re.compile(
    r"(KEY|TOKEN|SECRET|PASSWORD|PASSWD|CREDENTIALS?)$|API_?KEY|^AWS_.*(KEY|TOKEN)|"
    r"^CLOUDFLARE_ACCOUNT_ID$|^RENDER_SERVICE_ID$",
    re.IGNORECASE,
)


def sanitize_project_name(name):
    """Normalize a name into a valid Cloudflare Pages project slug."""
    slug = PROJECT_SLUG_RE.sub("-", (name or "site").strip().lower()).strip("-")
    return slug[:58] or "site"


def toml_value(text, key):
    match = re.search(rf"""^\s*{key}\s*=\s*["']([^"']+)["']""", text, re.MULTILINE)
    return match.group(1) if match else None


def tail(output, lines=ERROR_LINES):
    return "\n".join((output or "").strip().splitlines()[-lines:])


def is_blocked_path(rel_parts):
    """Return a reason if a relative path inside the build folder must not be uploaded."""
    for part in rel_parts:
        low = part.lower()
        if low in BLOCKED_NAMES:
            return f"contains forbidden file/folder '{part}'"
        if any(low == prefix or low.startswith(prefix) for prefix in BLOCKED_PREFIXES):
            return f"contains forbidden secret/state file '{part}'"
        if low.endswith(BLOCKED_SUFFIXES):
            return f"contains forbidden key/certificate file '{part}'"
    return None


def scan_build_output(dist_dir):
    """Check dist_dir for forbidden files (.env, keys, .git, .loom*) and secret strings.

    Returns a list of problem descriptions. Never includes secret values in its messages.
    """
    dist = Path(dist_dir)
    if not dist.is_dir():
        return [f"Build output folder '{dist.name}' does not exist."]

    problems = []
    env_secrets = [
        (name, value)
        for name, value in os.environ.items()
        if value and len(value) >= 12 and SECRET_ENV_SCAN_RE.search(name)
    ]
    file_count = 0

    for path in sorted(dist.rglob("*")):
        rel = path.relative_to(dist)
        blocked = is_blocked_path(rel.parts)
        if blocked:
            problems.append(f"Refusing to upload '{rel.as_posix()}': {blocked}.")
            continue
        if not path.is_file() or path.is_symlink():
            continue
        file_count += 1
        try:
            size = path.stat().st_size
            if size > MAX_SCAN_BYTES:
                continue
            data = path.read_bytes()
        except OSError:
            continue
        if b"\0" in data[:8000]:
            continue
        text = data.decode("utf-8", errors="ignore")
        for label, pattern in SECRET_PATTERNS:
            if pattern.search(text):
                problems.append(
                    f"Refusing to upload '{rel.as_posix()}': looks like it contains a {label}."
                )
        for env_name, env_value in env_secrets:
            if env_value in text:
                problems.append(
                    f"Refusing to upload '{rel.as_posix()}': contains the value of {env_name}."
                )

    if file_count == 0 and not problems:
        problems.append(f"Build output folder '{dist.name}' is empty.")
    return problems


def detect_dist_dir(root):
    """Locate the static build output directory relative to root."""
    root = Path(root)
    toml_path = root / CONFIG
    if toml_path.is_file():
        text = toml_path.read_bytes().decode("utf-8", errors="replace")
        configured = toml_value(text, "pages_build_output_dir")
        if configured:
            return configured.strip("./")
    for candidate in DIST_CANDIDATES:
        if (root / candidate).is_dir():
            return candidate
    return "dist"


def detect_app_name(root):
    root = Path(root)
    toml_path = root / CONFIG
    if toml_path.is_file():
        text = toml_path.read_bytes().decode("utf-8", errors="replace")
        configured = toml_value(text, "name")
        if configured:
            return sanitize_project_name(configured)
    pkg_path = root / "package.json"
    if pkg_path.is_file():
        try:
            data = json.loads(pkg_path.read_text(encoding="utf-8"))
            if isinstance(data, dict) and data.get("name"):
                candidate = sanitize_project_name(str(data["name"]))
                if candidate not in GENERIC_APP_NAMES:
                    return candidate
        except (OSError, ValueError):
            pass
    return sanitize_project_name(root.name)


def select_production_url(output, fallback_app):
    """Return the single-level https://<project>.pages.dev URL from Wrangler output.

    Wrangler prints immutable/branch preview URLs like https://<hash>.<slug>.pages.dev
    or https://master.<slug>.pages.dev, which can fail SSL handshakes right after
    project creation. Extracting <slug> also preserves Cloudflare's suffix (e.g. app-dx3).
    """
    urls = [u.rstrip("/.") for u in URL_RE.findall(output or "")]
    for url in urls:
        match = SUBDOMAIN_URL_RE.match(url)
        if match:
            slug = match.group(1).lower()
            return f"https://{slug}.pages.dev"
    return f"https://{fallback_app}.pages.dev"


def has_build_script(root):
    pkg_path = Path(root) / "package.json"
    if not pkg_path.is_file():
        return False
    try:
        data = json.loads(pkg_path.read_text(encoding="utf-8"))
        scripts = data.get("scripts") if isinstance(data, dict) else None
        return isinstance(scripts, dict) and bool(scripts.get("build"))
    except (OSError, ValueError):
        return False


class PagesProvider(Provider):
    name = "pages"
    title = "Cloudflare Pages"
    cli = "npx"
    install_hint = "https://nodejs.org/ (requires Node.js for pinned Wrangler CLI)"
    logins = (f"set {TOKEN_ENV} and {ACCOUNT_ENV} in ~/.loom/credentials.json",)
    env_vars = (TOKEN_ENV, ACCOUNT_ENV)

    def __init__(self, app=None):
        self.app = app
        self.last_deployment_id = None
        self.dist_dir = "dist"

    def available(self):
        return bool(find_cli("node") and (find_cli("npx") or find_cli("wrangler")))

    def wrangler_prefix(self):
        """Invoke pinned Wrangler version via npx, falling back to local wrangler."""
        if find_cli("npx"):
            return ["npx", "--yes", f"wrangler@{WRANGLER_VERSION}"]
        return ["wrangler"]

    def run(self, *args, cwd=None):
        cmd = self.wrangler_prefix() + list(args)
        code, output = run_cli(cmd, cwd=cwd)
        return code, redact_secrets(output, self.env_vars)

    def whoami(self):
        if os.environ.get(TOKEN_ENV) and os.environ.get(ACCOUNT_ENV):
            return f"Cloudflare Pages ({TOKEN_ENV} set)"
        return None

    def missing(self):
        problems = []
        if not find_cli("node"):
            problems.append(f"Install Node.js: {self.install_hint}")
        elif not (find_cli("npx") or find_cli("wrangler")):
            problems.append(f"Install npx/Wrangler: {self.install_hint}")
        for var in self.env_vars:
            if not os.environ.get(var):
                problems.append(
                    f"Set {var} in ~/.loom/credentials.json (chmod 600) or your environment."
                )
        return problems

    def plan(self, root):
        root = Path(root)
        self.app = sanitize_project_name(self.app or detect_app_name(root))
        self.dist_dir = detect_dist_dir(root)
        config = CONFIG if (root / CONFIG).is_file() else self.dist_dir
        return Plan(self.name, app=self.app, config=config)

    def build_commands(self, root):
        if has_build_script(root):
            return ["npm run build"]
        return []

    def precheck_output(self, root):
        """Scan the built static folder for forbidden files and secret-looking strings."""
        dist_path = Path(root) / (self.dist_dir or detect_dist_dir(root))
        return scan_build_output(dist_path)

    def ensure_project(self, root):
        """Create the Cloudflare Pages project on first use; ignore 'already exists'."""
        code, output = self.run(
            "pages",
            "project",
            "create",
            self.app,
            "--production-branch=main",
            cwd=root,
        )
        if code == 0:
            return
        low = (output or "").lower()
        if "already exists" in low or "project name is already taken" in low:
            return
        raise DeployError(
            f"wrangler pages project create failed (exit code {code}):\n"
            f"{redact_secrets(tail(output), self.env_vars)}"
        )

    def deploy(self, root):
        root = Path(root)
        self.app = sanitize_project_name(self.app or detect_app_name(root))
        self.dist_dir = self.dist_dir or detect_dist_dir(root)
        dist_path = root / self.dist_dir

        # Defense in depth: always refuse forbidden files or secrets right before upload
        problems = scan_build_output(dist_path)
        if problems:
            raise DeployError("\n".join(problems))

        self.ensure_project(root)
        code, output = self.run(
            "pages",
            "deploy",
            self.dist_dir,
            "--project-name",
            self.app,
            "--branch=main",
            cwd=root,
        )
        if code:
            raise DeployError(
                f"wrangler pages deploy failed (exit code {code}):\n"
                f"{redact_secrets(tail(output), self.env_vars)}"
            )
        url = select_production_url(output, self.app)
        uuids = UUID_RE.findall(output or "")
        self.last_deployment_id = uuids[-1] if uuids else None
        return url

    @property
    def logs_hint(self):
        return "Cloudflare Pages dashboard -> Deployments"

    def status(self, url):
        return f"Cloudflare Pages ({self.app}): {url}"

    def rollback(self, root=None):
        raise DeployError(
            "Automated Cloudflare Pages rollback isn't enabled yet; confirm the deployment"
            " ID in the Cloudflare Pages dashboard (Phase 5)."
        )
