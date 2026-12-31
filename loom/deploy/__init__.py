"""
Deploying a /project (see loom/ship.py): the providers loom can ship to, each through its
own command-line tool.

A provider is an adapter with:

  name, title    like fly and Fly.io
  cli            the command it runs, like flyctl
  install_hint   where to get the command
  logins         how to log in, like "flyctl auth login"
  env_vars       the NAMES of environment variables the command reads instead
  available()    whether its command is installed
  whoami()       the account it's logged in as, or None
  plan(root)     what it would deploy: Plan(app, region, config, problems)
  deploy(root)   deploys, and returns the app's URL
  status(url)    a line on how the app is doing
  rollback()     goes back to the release before, and says which

loom never stores, asks for or writes tokens: the provider's command logs in on its own,
or reads its environment variables. When something is missing, loom says what to install
or how to log in, and stops.

Fly.io (loom/deploy/fly.py) is the first provider; Render and Vercel can be added the same
way, in PROVIDERS.
"""

import json
import os
import re
import shutil
import ssl
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field

# How long a provider's command may run, in seconds: a deploy builds an image
CLI_TIMEOUT = 900
# The smoke test / health check: paths, increasing cold-start waits, and timeout
SMOKE_PATHS = ("/api/health", "/health", "/")
SMOKE_ATTEMPTS = 5
SMOKE_DELAY = 3
SMOKE_BACKOFF_DELAYS = (2, 4, 8, 15, 25)
SMOKE_TIMEOUT = 10
MAX_ASSETS_CHECKED = 10
SRC_OR_HREF_RE = re.compile(
    r"""<script\b[^>]*\bsrc=["']([^"']+)["']"""
    r"""|<link\b(?=[^>]*\brel=["']stylesheet["'])[^>]*\bhref=["']([^"']+)["']""",
    re.IGNORECASE,
)


class DeployError(Exception):
    pass


@dataclass
class Plan:
    """What a provider would deploy."""

    provider: str
    app: str = None
    region: str = None
    config: str = None
    # What stops it deploying, like a missing config file
    problems: list = field(default_factory=list)


def find_cli(name):
    """The path of command name, or None if it isn't installed."""
    return shutil.which(name)


def run_cli(args, cwd=None, timeout=CLI_TIMEOUT):
    """Run a provider's command, args, without stdin. Returns (exit code, output). Its
    environment is loom's own, so it can read the tokens the user set for it."""
    path = find_cli(args[0])
    if not path:
        raise DeployError(f"{args[0]} isn't installed")
    try:
        proc = subprocess.run(
            [path] + list(args[1:]),
            cwd=cwd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        raise DeployError(f"{' '.join(args[:3])} took more than {timeout} seconds")
    except OSError as err:
        raise DeployError(f"Unable to run {args[0]}: {err}")
    return proc.returncode, proc.stdout.decode("utf-8", errors="replace")


class Provider:
    """A deploy provider. Subclasses fill in the class attributes and the methods."""

    name = None
    title = None
    cli = None
    install_hint = None
    logins = ()
    env_vars = ()

    def available(self):
        return bool(find_cli(self.cli))

    def whoami(self):
        raise NotImplementedError

    def plan(self, root):
        raise NotImplementedError

    def deploy(self, root):
        raise NotImplementedError

    @property
    def logs_hint(self):
        return f"{self.cli} logs"

    def status(self, url):
        raise NotImplementedError

    def rollback(self):
        raise NotImplementedError

    def missing(self):
        """What the user has to do before loom can deploy, as lines, or [] when ready."""
        if not self.available():
            return [f"Install {self.cli}: {self.install_hint}"]
        if self.whoami():
            return []
        lines = [f"{self.cli} isn't logged in. Log in with: {' or '.join(self.logins)}"]
        if self.env_vars:
            lines.append(
                f"or set {' or '.join(self.env_vars)} in the environment loom runs in."
                " loom doesn't store, ask for or write tokens."
            )
        return lines


def providers():
    """The providers, by name."""
    from .fly import FlyProvider
    from .pages import PagesProvider
    from .render import RenderProvider

    return {provider.name: provider for provider in (FlyProvider, PagesProvider, RenderProvider)}


PROVIDERS = ("fly", "pages", "render")
DEFAULT_PROVIDER = "fly"


def get_provider(name, app=None):
    try:
        provider = providers()[name]
    except KeyError:
        raise DeployError(
            f"loom can't deploy to {name!r}; it can deploy to: {', '.join(PROVIDERS)}"
        )
    return provider(app=app)


def _ssl_context():
    """Return a verified SSL context, using certifi's CA bundle when available.

    On macOS python.org installs, the bundled OpenSSL cert.pem may be missing even
    though certifi is installed in the virtualenv.
    """
    try:
        import certifi

        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        return ssl.create_default_context()


def extract_asset_urls(page_url, html_text):
    """Return same-origin stylesheet/script asset URLs found in an HTML page."""
    if not html_text:
        return []
    origin = urllib.parse.urlsplit(page_url)
    seen = set()
    assets = []
    for match in SRC_OR_HREF_RE.finditer(html_text):
        raw = (match.group(1) or match.group(2) or "").strip()
        if not raw or raw.startswith(("data:", "javascript:", "mailto:")):
            continue
        resolved = urllib.parse.urljoin(page_url, raw)
        parts = urllib.parse.urlsplit(resolved)
        if parts.scheme not in ("http", "https"):
            continue
        if parts.netloc != origin.netloc:
            continue
        if resolved in seen:
            continue
        seen.add(resolved)
        assets.append(resolved)
        if len(assets) >= MAX_ASSETS_CHECKED:
            break
    return assets


def _validate_health_body(path, content_type, body_text):
    """Validate response body for JSON health endpoints and HTML web pages."""
    is_health = path.rstrip("/").endswith("/health")
    stripped = (body_text or "").strip()
    if is_health:
        if not stripped:
            return False, "empty health body"
        if "json" in (content_type or "").lower() or stripped.startswith("{"):
            try:
                data = json.loads(stripped)
            except ValueError:
                return False, "invalid JSON in health body"
            if isinstance(data, dict) and data.get("status") == "ok":
                return True, "ok"
            return False, f"unexpected health body: {stripped[:80]}"
        if "ok" in stripped.lower():
            return True, "ok"
        return False, f"unexpected health body: {stripped[:80]}"
    if not stripped:
        return False, "empty response body"
    return True, "ok"


def _check_page_assets(page_url, html_text, context):
    """Verify same-origin JS/CSS assets referenced by a web page return HTTP 200."""
    assets = extract_asset_urls(page_url, html_text)
    for asset_url in assets:
        try:
            req = urllib.request.Request(asset_url, headers={"User-Agent": "loom-smoke-test"})
            with urllib.request.urlopen(req, timeout=SMOKE_TIMEOUT, context=context) as resp:
                if resp.status != 200:
                    return False, f"asset {asset_url} answered {resp.status}"
        except urllib.error.HTTPError as err:
            return False, f"asset {asset_url} answered {err.code}"
        except (urllib.error.URLError, OSError, ValueError) as err:
            reason = getattr(err, "reason", err)
            return False, f"asset {asset_url} failed: {reason}"
    return True, len(assets)


def smoke_test(
    url,
    paths=SMOKE_PATHS,
    attempts=None,
    delay=None,
    delays=None,
    check_assets=False,
    require_body=False,
    sleeper=time.sleep,
):
    """Check that the app at url answers with HTTP 200 and expected body.

    Supports increasing cold-start waits (delays), optional health-body validation
    (require_body), and verifying same-origin JS/CSS assets on web pages (check_assets).
    Returns (ok, what happened).
    """
    if delays is not None:
        wait_schedule = tuple(delays)
        total_attempts = max(1, len(wait_schedule) + 1)
    elif delay is not None or attempts is not None:
        total_attempts = max(1, SMOKE_ATTEMPTS if attempts is None else attempts)
        step = SMOKE_DELAY if delay is None else delay
        wait_schedule = tuple(step for _ in range(max(0, total_attempts - 1)))
    else:
        wait_schedule = SMOKE_BACKOFF_DELAYS
        total_attempts = len(wait_schedule) + 1

    context = _ssl_context()
    last = "no answer"
    for attempt in range(total_attempts):
        if attempt:
            wait = wait_schedule[min(attempt - 1, len(wait_schedule) - 1)]
            if wait:
                sleeper(wait)
        for path in paths:
            target = url.rstrip("/") + path
            try:
                request = urllib.request.Request(target, headers={"User-Agent": "loom-smoke-test"})
                with urllib.request.urlopen(
                    request, timeout=SMOKE_TIMEOUT, context=context
                ) as response:
                    status = response.status
                    if status != 200 and require_body:
                        last = f"GET {path} answered {status}"
                        continue
                    body_text = ""
                    content_type = ""
                    if require_body or check_assets:
                        raw = response.read(200_000)
                        body_text = raw.decode("utf-8", errors="replace") if raw else ""
                        headers = getattr(response, "headers", None)
                        content_type = headers.get("Content-Type", "") if headers else ""
                    if require_body:
                        ok_body, detail = _validate_health_body(path, content_type, body_text)
                        if not ok_body:
                            last = f"GET {path} answered {status} ({detail})"
                            continue
                    if check_assets and not path.rstrip("/").endswith("/health"):
                        if "html" in content_type.lower() or "<html" in body_text.lower():
                            ok_assets, info = _check_page_assets(target, body_text, context)
                            if not ok_assets:
                                last = f"GET {path} answered {status}, but {info}"
                                continue
                            if info:
                                return True, f"GET {path} answered {status} ({info} assets ok)"
                    return True, f"GET {path} answered {status}"
            except urllib.error.HTTPError as err:
                last = f"GET {path} answered {err.code}"
            except (urllib.error.URLError, OSError, ValueError) as err:
                reason = getattr(err, "reason", err)
                last = f"GET {path} failed: {reason}"
    return False, last


def environment_names(provider):
    """The provider's environment variables that are set, by name only."""
    return [name for name in provider.env_vars if os.environ.get(name)]


def redact_secrets(text, env_vars=()):
    """Replace any non-empty value of env_vars present in text with [REDACTED]."""
    if not text:
        return text
    cleaned = str(text)
    for name in env_vars:
        value = os.environ.get(name)
        if value and len(value) >= 4:
            cleaned = cleaned.replace(value, "[REDACTED]")
    return cleaned
