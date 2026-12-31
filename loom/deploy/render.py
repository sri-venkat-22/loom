"""Render backend deployment, polling, log fetching, and rollback via the Render REST API.

Uses Python's standard library HTTP client with the verified SSL context (certifi when
available), so no external Render CLI is required. Secrets live in ~/.loom/credentials.json
(chmod 600) or the environment and are always redacted before display or logging.
"""

import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from . import DeployError, Plan, Provider, _ssl_context, redact_secrets
from .pages import (
    MAX_SCAN_BYTES,
    SECRET_PATTERNS,
    is_blocked_path,
    sanitize_project_name,
)

API_BASE = "https://api.render.com/v1"
CONFIG = "render.yaml"
API_KEY_ENV = "RENDER_API_KEY"
SERVICE_ID_ENV = "RENDER_SERVICE_ID"
HTTP_TIMEOUT = 20

# Increasing waits (seconds) while polling Render builds / deploys
POLL_DELAYS = (3, 5, 10, 15, 20, 30)
POLL_TIMEOUT = 600
MAX_POLL_NETWORK_ERRORS = 4
LOG_LINES = 25

LIVE_STATUSES = ("live",)
FAILED_STATUSES = (
    "build_failed",
    "update_failed",
    "pre_deploy_failed",
    "canceled",
    "deactivated",
)
SERVICE_ID_COMMENT_RE = re.compile(r"^\s*#\s*service_id\s*:\s*(srv-[A-Za-z0-9]+)\s*$", re.M)
SKIP_SCAN_DIRS = frozenset({".git", ".loom", "node_modules", ".venv", "venv", "__pycache__"})


def render_yaml_template(name, health_path="/api/health"):
    """Return a free-tier Docker Blueprint (render.yaml) listening on PORT."""
    slug = sanitize_project_name(name)
    return (
        "# Render Blueprint for a free-tier Docker web service.\n"
        "# Note: free services sleep after 15 idle minutes and local files are ephemeral.\n"
        "# Do not rely on SQLite for permanent storage; free Postgres expires after 30 days.\n"
        "# After creating the service once in Render, optionally record its ID below:\n"
        "# service_id: srv-REPLACE_ME\n"
        "services:\n"
        "  - type: web\n"
        f"    name: {slug}\n"
        "    runtime: docker\n"
        "    plan: free\n"
        "    dockerfilePath: ./Dockerfile\n"
        f"    healthCheckPath: {health_path}\n"
        "    autoDeploy: false\n"
        "    envVars:\n"
        "      - key: PORT\n"
        '        value: "8000"\n'
    )


def write_render_yaml(root, name=None, health_path="/api/health"):
    """Write render.yaml in root if missing. Returns its Path."""
    root = Path(root)
    path = root / CONFIG
    if not path.is_file():
        app_name = name or root.name
        path.write_text(render_yaml_template(app_name, health_path=health_path), encoding="utf-8")
    return path


def parse_render_yaml(text):
    """Extract service name, optional service_id, healthCheckPath, and sync:false env keys."""
    info = {
        "name": None,
        "service_id": None,
        "health_path": "/api/health",
        "required_env_vars": [],
    }
    if not text:
        return info
    comment_match = SERVICE_ID_COMMENT_RE.search(text)
    if comment_match:
        info["service_id"] = comment_match.group(1)

    parsed = None
    try:
        import yaml

        parsed = yaml.safe_load(text)
    except Exception:
        parsed = None

    if isinstance(parsed, dict):
        services = parsed.get("services")
        if isinstance(services, list) and services and isinstance(services[0], dict):
            svc = services[0]
            if svc.get("name"):
                info["name"] = str(svc["name"]).strip()
            if svc.get("id") and str(svc["id"]).startswith("srv-"):
                info["service_id"] = str(svc["id"]).strip()
            if svc.get("healthCheckPath"):
                info["health_path"] = str(svc["healthCheckPath"]).strip()
            env_vars = svc.get("envVars")
            if isinstance(env_vars, list):
                for entry in env_vars:
                    if not isinstance(entry, dict):
                        continue
                    key = str(entry.get("key") or "").strip()
                    if entry.get("sync") is False and key:
                        info["required_env_vars"].append(key)
    return info


def load_render_config(root):
    path = Path(root) / CONFIG
    if not path.is_file():
        return parse_render_yaml("")
    text = path.read_bytes().decode("utf-8", errors="replace")
    return parse_render_yaml(text)


def detect_app_name(root):
    info = load_render_config(root)
    if info.get("name"):
        return sanitize_project_name(info["name"])
    return sanitize_project_name(Path(root).name)


def resolve_service_id(root, explicit=None):
    if explicit and str(explicit).startswith("srv-"):
        return str(explicit).strip()
    env_id = os.environ.get(SERVICE_ID_ENV, "").strip()
    if env_id:
        return env_id
    info = load_render_config(root)
    return info.get("service_id")


def scan_tracked_secrets(root, git_repo=None):
    """Scan tracked repo files for forbidden names or secret-looking strings.

    Returns a list of problem messages. Never includes secret values.
    """
    root = Path(root)
    rel_paths = []
    if git_repo is not None:
        try:
            listed = git_repo.git.ls_files()
            rel_paths = [Path(line.strip()) for line in listed.splitlines() if line.strip()]
        except Exception:
            rel_paths = []
    if not rel_paths:
        for path in sorted(root.rglob("*")):
            if any(part in SKIP_SCAN_DIRS for part in path.relative_to(root).parts):
                continue
            if path.is_file():
                rel_paths.append(path.relative_to(root))

    problems = []
    for rel in rel_paths:
        blocked = is_blocked_path(rel.parts)
        if blocked:
            problems.append(f"Refusing to deploy committed '{rel.as_posix()}': {blocked}.")
            continue
        full = root / rel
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
                    f"Refusing to deploy committed '{rel.as_posix()}': looks like it contains"
                    f" a {label}."
                )
    return problems


def _extract_error_message(raw_body):
    if not raw_body:
        return ""
    try:
        data = json.loads(raw_body)
        if isinstance(data, dict) and data.get("message"):
            return str(data["message"])
    except (ValueError, TypeError):
        pass
    return str(raw_body).strip()[:400]


class RenderProvider(Provider):
    name = "render"
    title = "Render"
    cli = "render"
    install_hint = "No CLI needed; uses Render REST API with RENDER_API_KEY."
    logins = (f"set {API_KEY_ENV} and {SERVICE_ID_ENV} in ~/.loom/credentials.json",)
    env_vars = (API_KEY_ENV, SERVICE_ID_ENV)

    def __init__(self, app=None, service_id=None, api_base=API_BASE):
        self.app = app
        self.service_id = service_id
        self.api_base = api_base.rstrip("/")
        self.last_deployment_id = None
        self.health_path = "/api/health"

    @property
    def logs_hint(self):
        return "Render dashboard -> Logs"

    def available(self):
        return True

    def whoami(self):
        if os.environ.get(API_KEY_ENV):
            return f"Render ({API_KEY_ENV} set)"
        return None

    def missing(self):
        problems = []
        if not os.environ.get(API_KEY_ENV):
            problems.append(
                f"Set {API_KEY_ENV} in ~/.loom/credentials.json (chmod 600) or your environment."
            )
        return problems

    def plan(self, root):
        root = Path(root)
        info = load_render_config(root)
        self.app = sanitize_project_name(self.app or info.get("name") or root.name)
        self.health_path = info.get("health_path") or "/api/health"
        self.service_id = resolve_service_id(root, explicit=self.service_id)
        problems = []
        if not (root / CONFIG).is_file():
            problems.append(
                "There's no render.yaml. The Launch agent writes one for Render, or generate"
                " one from the fastapi-react template."
            )
        if not (root / "Dockerfile").is_file():
            problems.append(
                "There's no Dockerfile listening on PORT. Add one before deploying to Render."
            )
        if not self.service_id:
            problems.append(
                f"Set {SERVICE_ID_ENV} (e.g. srv-...) in ~/.loom/credentials.json or add"
                " '# service_id: srv-...' to render.yaml after creating the free web service"
                " once in Render."
            )
        return Plan(self.name, app=self.app, config=CONFIG, problems=problems)

    def _request(self, method, path, payload=None):
        token = os.environ.get(API_KEY_ENV, "").strip()
        if not token:
            raise DeployError(f"{API_KEY_ENV} is not set.")
        url = f"{self.api_base}{path}"
        headers = {
            "Authorization": f"Bearer {token}",
            "Accept": "application/json",
            "User-Agent": "loom-render-deploy",
        }
        data = None
        if payload is not None:
            data = json.dumps(payload).encode("utf-8")
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(
                req, timeout=HTTP_TIMEOUT, context=_ssl_context()
            ) as response:
                body = response.read().decode("utf-8", errors="replace")
                if not body.strip():
                    return None
                return json.loads(body)
        except urllib.error.HTTPError as err:
            raw = ""
            try:
                raw = err.read().decode("utf-8", errors="replace")
            except OSError:
                pass
            detail = redact_secrets(_extract_error_message(raw), self.env_vars)
            raise DeployError(f"Render API {method} {path} failed ({err.code}): {detail}")
        except (urllib.error.URLError, OSError, ValueError) as err:
            reason = redact_secrets(str(getattr(err, "reason", err)), self.env_vars)
            raise DeployError(f"Render API {method} {path} failed: {reason}")

    def check_env_vars(self, root):
        """Confirm required envVar names (sync: false) exist on Render (never reads values)."""
        required = load_render_config(root).get("required_env_vars") or []
        if not required:
            return []
        if not self.service_id:
            return [f"Missing {SERVICE_ID_ENV} to verify required env vars: {', '.join(required)}."]
        try:
            data = self._request("GET", f"/services/{self.service_id}/env-vars")
        except DeployError as err:
            return [f"Could not verify Render env var names: {err}"]
        present = set()
        if isinstance(data, list):
            for item in data:
                env_item = item.get("envVar") if isinstance(item, dict) else None
                if isinstance(env_item, dict) and env_item.get("key"):
                    present.add(str(env_item["key"]))
                elif isinstance(item, dict) and item.get("key"):
                    present.add(str(item["key"]))
        missing = [name for name in required if name not in present]
        if missing:
            return [
                "Missing required environment variable(s) on Render service "
                f"{self.service_id}: {', '.join(missing)}. Add them in the Render dashboard"
                " before deploying."
            ]
        return []

    def fetch_service_url(self):
        try:
            data = self._request("GET", f"/services/{self.service_id}")
        except DeployError:
            return f"https://{self.app}.onrender.com"
        if isinstance(data, dict):
            details = data.get("serviceDetails") or {}
            if isinstance(details, dict) and details.get("url"):
                return str(details["url"]).rstrip("/")
        return f"https://{self.app}.onrender.com"

    def trigger_deploy(self, commit=None):
        payload = {"commitId": commit} if commit else {}
        data = self._request("POST", f"/services/{self.service_id}/deploys", payload=payload)
        if not isinstance(data, dict) or not data.get("id"):
            raise DeployError("Render API did not return a deploy ID.")
        return data

    def recent_logs(self, deploy_id=None, limit=LOG_LINES):
        """Fetch recent service/deploy logs if available; redact secrets before returning."""
        if not self.service_id:
            return ""
        params = {"limit": str(limit)}
        if deploy_id:
            params["deployId"] = str(deploy_id)
        query = urllib.parse.urlencode(params)
        try:
            data = self._request("GET", f"/services/{self.service_id}/logs?{query}")
        except DeployError:
            return ""
        lines = []
        if isinstance(data, list):
            for entry in data:
                if isinstance(entry, dict) and entry.get("message"):
                    lines.append(str(entry["message"]).rstrip())
                elif isinstance(entry, str):
                    lines.append(entry.rstrip())
        elif isinstance(data, dict):
            logs = data.get("logs") or []
            if isinstance(logs, list):
                for entry in logs:
                    if isinstance(entry, dict) and entry.get("message"):
                        lines.append(str(entry["message"]).rstrip())
        return redact_secrets("\n".join(lines[-limit:]), self.env_vars)

    def poll_deploy(
        self,
        deploy_id,
        delays=None,
        timeout=None,
        sleeper=time.sleep,
        clock=time.monotonic,
    ):
        """Poll a Render deploy until live, failed, or timed out.

        Uses increasing waits and tolerates transient network errors up to
        MAX_POLL_NETWORK_ERRORS consecutive failures.
        """
        delays = tuple(delays) if delays is not None else POLL_DELAYS
        timeout = POLL_TIMEOUT if timeout is None else timeout
        deadline = clock() + timeout
        attempt = 0
        net_errors = 0
        last_status = "unknown"

        while True:
            try:
                data = self._request("GET", f"/services/{self.service_id}/deploys/{deploy_id}")
                net_errors = 0
                if isinstance(data, dict):
                    last_status = str(data.get("status") or "unknown").lower()
            except DeployError as err:
                net_errors += 1
                if net_errors >= MAX_POLL_NETWORK_ERRORS:
                    raise DeployError(
                        f"Lost connection while polling Render deploy {deploy_id}: {err}"
                    )
                last_status = "network_error"

            if last_status in LIVE_STATUSES:
                return data
            if last_status in FAILED_STATUSES:
                logs = self.recent_logs(deploy_id)
                tail_msg = f"\nRecent logs:\n{logs}" if logs else ""
                raise DeployError(
                    f"Render deploy {deploy_id} ended with status '{last_status}'.{tail_msg}"
                )
            if clock() >= deadline:
                raise DeployError(
                    f"Timed out waiting for Render deploy {deploy_id} (last status: {last_status})."
                )
            wait = delays[min(attempt, len(delays) - 1)] if delays else 0
            attempt += 1
            if wait:
                sleeper(wait)

    def deploy(self, root, commit=None):
        self.service_id = resolve_service_id(root, explicit=self.service_id)
        if not self.service_id:
            raise DeployError(
                f"Set {SERVICE_ID_ENV} in ~/.loom/credentials.json or render.yaml before"
                " deploying to Render."
            )
        self.app = sanitize_project_name(self.app or detect_app_name(root))
        started = self.trigger_deploy(commit=commit)
        deploy_id = started["id"]
        self.last_deployment_id = deploy_id
        self.poll_deploy(deploy_id)
        return self.fetch_service_url()

    def status(self, url):
        return f"Render ({self.app}): {url}"

    def list_deploys(self):
        """Return Render deploys for this service, newest first."""
        data = self._request("GET", f"/services/{self.service_id}/deploys?limit=20")
        result = []
        if isinstance(data, list):
            for entry in data:
                dep = entry.get("deploy") if isinstance(entry, dict) else None
                if isinstance(dep, dict):
                    result.append(dep)
                elif isinstance(entry, dict) and entry.get("id"):
                    result.append(entry)
        return result

    def pick_rollback_target(self, current_id=None, current_commit=None, history=None):
        """Pick the most recent healthy Render deploy earlier than the current one."""
        # First check Loom's recorded deployment history (newest last -> iterate reversed)
        for item in reversed(history or ()):
            if item.get("provider") != self.name:
                continue
            if not item.get("healthy"):
                continue
            dep_id = item.get("deployment_id")
            commit = item.get("commit")
            if current_id and dep_id == current_id:
                continue
            if current_commit and commit and commit == current_commit:
                continue
            if commit or dep_id:
                return {"id": dep_id, "commit": commit}

        # Fallback: query Render's deploy history for the last earlier live deploy
        for dep in self.list_deploys():
            status = str(dep.get("status") or "").lower()
            if status not in LIVE_STATUSES:
                continue
            dep_id = dep.get("id")
            commit_obj = dep.get("commit")
            commit = commit_obj.get("id") if isinstance(commit_obj, dict) else commit_obj
            if current_id and dep_id == current_id:
                continue
            if current_commit and commit and str(commit).startswith(str(current_commit)):
                continue
            if commit or dep_id:
                return {"id": dep_id, "commit": commit}
        return None

    def rollback(self, root=None, current_id=None, current_commit=None, history=None):
        """Redeploy the last healthy Render release. Never rolls back database changes."""
        if root is not None:
            self.service_id = resolve_service_id(root, explicit=self.service_id)
        if not self.service_id:
            raise DeployError(f"Set {SERVICE_ID_ENV} before rolling back on Render.")
        target = self.pick_rollback_target(
            current_id=current_id, current_commit=current_commit, history=history
        )
        if not target:
            raise DeployError("No earlier healthy Render deployment found to roll back to.")
        if target.get("commit"):
            started = self.trigger_deploy(commit=target["commit"])
            new_id = started["id"]
        else:
            data = self._request(
                "POST",
                f"/services/{self.service_id}/rollback",
                payload={"deployId": target["id"]},
            )
            new_id = data["id"] if isinstance(data, dict) and data.get("id") else target["id"]
        self.last_deployment_id = new_id
        self.poll_deploy(new_id)
        short = (target.get("commit") or target.get("id") or "")[:12]
        return f"deploy {short} (database changes are never rolled back automatically)"
