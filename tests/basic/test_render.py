import os
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import MagicMock, patch

from loom import tools
from loom.deploy import DeployError, extract_asset_urls, smoke_test
from loom.deploy.render import (
    RenderProvider,
    parse_render_yaml,
    scan_tracked_secrets,
    write_render_yaml,
)
from loom.io import InputOutput
from loom.orchestrator import Orchestrator
from loom.phases import PHASES_BY_KEY
from loom.ship import Ship, parse_ship
from loom.utils import GitTemporaryDirectory

FAKE_KEY = "rnd_secret_api_key_value_1234567890"
FAKE_SERVICE_ID = "srv-abc123def456"
FAKE_URL = "https://my-api.onrender.com"
FAKE_COMMIT_1 = "1111111111111111111111111111111111111111"
FAKE_COMMIT_2 = "2222222222222222222222222222222222222222"


def make_backend_project(root, service_id=FAKE_SERVICE_ID, extra_env=""):
    root = Path(root)
    (root / "Dockerfile").write_text(
        'FROM python:3.11-slim\nENV PORT=8000\nCMD ["sh","-c","uvicorn app:app --port ${PORT}"]\n',
        encoding="utf-8",
    )
    yaml_text = (
        (f"# service_id: {service_id}\n" if service_id else "")
        + "services:\n"
        "  - type: web\n"
        "    name: my-api\n"
        "    runtime: docker\n"
        "    plan: free\n"
        "    dockerfilePath: ./Dockerfile\n"
        "    healthCheckPath: /api/health\n"
        "    envVars:\n"
        "      - key: PORT\n"
        '        value: "8000"\n'
        f"{extra_env}"
    )
    (root / "render.yaml").write_text(yaml_text, encoding="utf-8")
    (root / "loom-project").mkdir(exist_ok=True)
    (root / PHASES_BY_KEY["launch"].document).write_text("# Deployment\n", encoding="utf-8")
    return root


def make_orchestrator(root, io=None, allow_deploy=False, stack="fastapi-react"):
    coder = MagicMock()
    coder.root = root
    coder.io = io or InputOutput(yes=None, pretty=False, fancy_input=False)
    coder.repo = None
    coder.project_settings = dict(allow_deploy=allow_deploy)
    coder.permissions = MagicMock(mode="ask")
    coder.total_cost = 0.0
    coder.total_tokens_sent = 0.0
    coder.total_tokens_received = 0.0
    coder.loom_commit_hashes = set()
    orch = Orchestrator(coder)
    orch.new_project("A FastAPI backend")
    orch.state.data["stack"] = dict(name=stack, template=stack)
    for key in ("idea", "planning", "design", "building", "testing", "launch"):
        orch.state.start(key)
        orch.state.finish(key)
        if key != "launch":
            orch.state.approve(key)
    orch.state.save()
    return orch


def fake_http_response(status=200, body=b"", content_type="application/json"):
    resp = MagicMock()
    resp.status = status
    resp.read.return_value = body
    resp.headers = {"Content-Type": content_type}
    resp.__enter__.return_value = resp
    resp.__exit__.return_value = False
    return resp


class TestRenderProvider(unittest.TestCase):
    def test_parse_ship_and_suggest_render(self):
        self.assertEqual(parse_ship("render"), ("render", False, False))
        self.assertEqual(parse_ship("render --release"), ("render", False, True))
        with GitTemporaryDirectory() as root:
            orch = make_orchestrator(root, stack="fastapi-react")
            self.assertEqual(Ship(orch).suggested_provider(), "render")
            orch.state.data["stack"] = dict(name="node-express-react", template=None)
            self.assertEqual(Ship(orch).suggested_provider(), "render")
            orch.state.data["stack"] = dict(name="other", template=None)
            (Path(root) / "render.yaml").write_text("services: []\n", encoding="utf-8")
            self.assertEqual(Ship(orch).suggested_provider(), "render")

    def test_render_yaml_generate_and_parse(self):
        with GitTemporaryDirectory() as root:
            path = write_render_yaml(root, name="My Cool API", health_path="/api/health")
            self.assertTrue(path.is_file())
            text = path.read_text(encoding="utf-8")
            self.assertIn("plan: free", text)
            self.assertIn("runtime: docker", text)
            self.assertIn("healthCheckPath: /api/health", text)
            info = parse_render_yaml(
                "# service_id: srv-xyz999\n"
                + text
                + "      - key: DATABASE_URL\n        sync: false\n"
            )
            self.assertEqual(info["name"], "my-cool-api")
            self.assertEqual(info["service_id"], "srv-xyz999")
            self.assertEqual(info["health_path"], "/api/health")
            self.assertEqual(info["required_env_vars"], ["DATABASE_URL"])

    def test_scrub_env_and_missing_checks(self):
        with patch.dict(
            os.environ,
            {
                "RENDER_API_KEY": FAKE_KEY,
                "RENDER_SERVICE_ID": FAKE_SERVICE_ID,
                "SAFE_VAR": "ok",
            },
        ):
            scrubbed = tools.scrub_env()
            self.assertNotIn("RENDER_API_KEY", scrubbed)
            self.assertNotIn("RENDER_SERVICE_ID", scrubbed)
            self.assertEqual(scrubbed.get("SAFE_VAR"), "ok")

        provider = RenderProvider()
        with patch.dict(os.environ, {}, clear=True):
            missing = provider.missing()
            self.assertTrue(any("RENDER_API_KEY" in m for m in missing))

        with GitTemporaryDirectory() as root:
            with patch.dict(os.environ, {"RENDER_API_KEY": FAKE_KEY}, clear=True):
                plan = provider.plan(root)
                self.assertTrue(any("render.yaml" in p for p in plan.problems))
                self.assertTrue(any("Dockerfile" in p for p in plan.problems))
                self.assertTrue(any("RENDER_SERVICE_ID" in p for p in plan.problems))

    def test_env_var_check_flags_missing_required_names(self):
        with GitTemporaryDirectory() as root:
            make_backend_project(
                root,
                extra_env="      - key: DATABASE_URL\n        sync: false\n",
            )
            provider = RenderProvider(service_id=FAKE_SERVICE_ID)
            with (
                patch.dict(os.environ, {"RENDER_API_KEY": FAKE_KEY}, clear=True),
                patch.object(provider, "_request", return_value=[{"envVar": {"key": "PORT"}}]),
            ):
                problems = provider.check_env_vars(root)
            self.assertEqual(len(problems), 1)
            self.assertIn("DATABASE_URL", problems[0])

            with (
                patch.dict(os.environ, {"RENDER_API_KEY": FAKE_KEY}, clear=True),
                patch.object(
                    provider,
                    "_request",
                    return_value=[{"envVar": {"key": "DATABASE_URL"}}],
                ),
            ):
                self.assertEqual(provider.check_env_vars(root), [])

    def test_poller_handles_live_failed_timeout_and_network_errors(self):
        provider = RenderProvider(app="my-api", service_id=FAKE_SERVICE_ID)
        waits = []

        # Transient network error -> building -> live
        with patch.object(
            provider,
            "_request",
            side_effect=[
                DeployError("temporary timeout"),
                {"id": "dep-1", "status": "build_in_progress"},
                {"id": "dep-1", "status": "live"},
            ],
        ):
            res = provider.poll_deploy("dep-1", delays=(1, 2, 4), timeout=60, sleeper=waits.append)
        self.assertEqual(res["status"], "live")
        self.assertEqual(waits, [1, 2])

        # Build failed -> includes redacted recent logs
        with (
            patch.dict(os.environ, {"RENDER_API_KEY": FAKE_KEY}),
            patch.object(
                provider,
                "_request",
                side_effect=[
                    {"id": "dep-2", "status": "build_failed"},
                    [{"message": f"boom with {FAKE_KEY}"}],
                ],
            ),
        ):
            with self.assertRaises(DeployError) as ctx:
                provider.poll_deploy("dep-2", delays=(0,), timeout=10, sleeper=lambda _: None)
        self.assertIn("build_failed", str(ctx.exception))
        self.assertIn("[REDACTED]", str(ctx.exception))
        self.assertNotIn(FAKE_KEY, str(ctx.exception))

        # Timeout
        ticks = iter([0, 0, 5, 15])
        with patch.object(
            provider, "_request", return_value={"id": "dep-3", "status": "build_in_progress"}
        ):
            with self.assertRaises(DeployError) as ctx:
                provider.poll_deploy(
                    "dep-3",
                    delays=(1,),
                    timeout=10,
                    sleeper=lambda _: None,
                    clock=lambda: next(ticks),
                )
        self.assertIn("Timed out", str(ctx.exception))

        # Repeated network errors abort cleanly
        with patch.object(provider, "_request", side_effect=DeployError("offline")):
            with self.assertRaises(DeployError) as ctx:
                provider.poll_deploy("dep-4", delays=(0,), timeout=60, sleeper=lambda _: None)
        self.assertIn("Lost connection", str(ctx.exception))

    def test_rollback_picks_last_healthy_or_explains_when_none(self):
        provider = RenderProvider(app="my-api", service_id=FAKE_SERVICE_ID)
        history = [
            {
                "provider": "render",
                "deployment_id": "dep-old-ok",
                "commit": FAKE_COMMIT_1,
                "healthy": True,
            },
            {
                "provider": "render",
                "deployment_id": "dep-bad",
                "commit": FAKE_COMMIT_2,
                "healthy": False,
            },
        ]

        calls = []

        def fake_req(method, path, payload=None):
            calls.append((method, path, payload))
            if method == "POST":
                return {"id": "dep-rollback", "status": "build_in_progress"}
            return {"id": "dep-rollback", "status": "live"}

        with patch.object(provider, "_request", side_effect=fake_req):
            result = provider.rollback(
                current_id="dep-bad",
                current_commit=FAKE_COMMIT_2,
                history=history,
            )
        self.assertIn(FAKE_COMMIT_1[:12], result)
        self.assertIn("never rolled back automatically", result)
        self.assertEqual(calls[0][2], {"commitId": FAKE_COMMIT_1})

        # Fallback to Render deploy API when no local history
        def fake_api_fallback(method, path, payload=None):
            if "deploys?limit=" in path:
                return [
                    {
                        "deploy": {
                            "id": "dep-cur",
                            "status": "live",
                            "commit": {"id": FAKE_COMMIT_2},
                        }
                    },
                    {
                        "deploy": {
                            "id": "dep-prev",
                            "status": "live",
                            "commit": {"id": FAKE_COMMIT_1},
                        }
                    },
                ]
            if method == "POST":
                return {"id": "dep-rb2", "status": "live"}
            return {"id": "dep-rb2", "status": "live"}

        with patch.object(provider, "_request", side_effect=fake_api_fallback):
            result2 = provider.rollback(
                current_id="dep-cur", current_commit=FAKE_COMMIT_2, history=[]
            )
        self.assertIn(FAKE_COMMIT_1[:12], result2)

        # None available -> clear error
        with patch.object(provider, "_request", return_value=[]):
            with self.assertRaises(DeployError) as ctx:
                provider.rollback(current_id="dep-cur", history=[])
        self.assertIn("No earlier healthy Render deployment", str(ctx.exception))

    def test_committed_secrets_and_unpushed_commit_block_deploy(self):
        with GitTemporaryDirectory() as root:
            make_backend_project(root)
            fake_anthropic = "sk-ant-" + "Z" * 28
            (Path(root) / "config.py").write_text(f'KEY = "{fake_anthropic}"\n', encoding="utf-8")
            problems = scan_tracked_secrets(root)
            joined = "\n".join(problems)
            self.assertIn("Anthropic API key", joined)
            self.assertNotIn(fake_anthropic, joined)

            # Committed secret blocks Render ship before any push
            io = InputOutput(yes=None, pretty=False, fancy_input=False)
            io.tool_error = MagicMock()
            orch = make_orchestrator(root, io=io, stack="fastapi-react")
            orch.coder.repo = MagicMock()
            orch.coder.repo.repo.git.status.return_value = ""
            orch.coder.repo.repo.git.ls_files.return_value = "config.py\n"
            orch.coder.repo.repo.remotes = [MagicMock()]
            orch.coder.repo.repo.head.commit.hexsha = FAKE_COMMIT_1
            orch.coder.repo.repo.active_branch.name = "main"
            orch.coder.repo.repo.git.branch.return_value = ""

            with patch.dict(
                os.environ,
                {"RENDER_API_KEY": FAKE_KEY, "RENDER_SERVICE_ID": FAKE_SERVICE_ID},
            ):
                ok = Ship(orch).ship("render")
            self.assertFalse(ok)
            err = " ".join(str(c.args[0]) for c in io.tool_error.call_args_list)
            self.assertIn("Anthropic API key", err)
            self.assertNotIn(fake_anthropic, err)

            # Without secrets: declining push blocks with "not been pushed"
            io.tool_error.reset_mock()
            io.confirm_ask = MagicMock(return_value=False)
            orch.coder.repo.repo.git.ls_files.return_value = "Dockerfile\nrender.yaml\n"
            with patch.dict(
                os.environ,
                {"RENDER_API_KEY": FAKE_KEY, "RENDER_SERVICE_ID": FAKE_SERVICE_ID},
            ):
                ok = Ship(orch).ship("render")
            self.assertFalse(ok)
            err = " ".join(str(c.args[0]) for c in io.tool_error.call_args_list)
            self.assertIn("not been pushed", err)

    def test_auto_commit_and_auto_push_interactive(self):
        with GitTemporaryDirectory() as root:
            make_backend_project(root)
            io = InputOutput(yes=None, pretty=False, fancy_input=False)
            io.confirm_ask = MagicMock(return_value=True)
            io.tool_output = MagicMock()
            io.tool_error = MagicMock()
            orch = make_orchestrator(root, io=io, stack="fastapi-react")
            repo = MagicMock()
            repo.git.status.side_effect = ["A  Dockerfile\n", ""]
            repo.git.ls_files.return_value = "Dockerfile\nrender.yaml\n"
            remote = MagicMock()
            remote.name = "origin"
            repo.remotes = [remote]
            repo.head.commit.hexsha = FAKE_COMMIT_1
            repo.active_branch.name = "main"
            repo.git.branch.side_effect = ["", "  origin/main\n"]
            orch.coder.repo = MagicMock(repo=repo)

            ship = Ship(orch)
            self.assertEqual(ship.auto_commit_clean_tree(), [])
            repo.git.add.assert_called_once_with("-A")
            repo.git.commit.assert_called_once()
            self.assertEqual(ship.ensure_pushed_for_render(), [])
            repo.git.push.assert_called_once_with("-u", "origin", "main")

            # Refuses to auto-commit a dirty .env file
            repo.git.status.side_effect = None
            repo.git.status.return_value = "?? .env\n"
            repo.git.add.reset_mock()
            problems = ship.auto_commit_clean_tree()
            self.assertTrue(any(".env" in p for p in problems))
            repo.git.add.assert_not_called()

    def test_ship_render_end_to_end_mocked(self):
        with GitTemporaryDirectory() as root:
            make_backend_project(root)
            io = InputOutput(yes=None, pretty=False, fancy_input=False)
            io.prompt_ask = MagicMock(return_value="my-api")
            io.tool_output = MagicMock()
            io.tool_error = MagicMock()
            orch = make_orchestrator(root, io=io, stack="fastapi-react")
            orch.run_tests = MagicMock(return_value=(True, "ok"))
            orch.coder.repo = MagicMock()
            orch.coder.repo.repo.git.status.return_value = ""
            orch.coder.repo.repo.git.ls_files.return_value = "Dockerfile\nrender.yaml\n"
            orch.coder.repo.repo.remotes = [MagicMock()]
            orch.coder.repo.repo.head.commit.hexsha = FAKE_COMMIT_1
            orch.coder.repo.repo.active_branch.name = "main"
            orch.coder.repo.repo.git.branch.return_value = "  origin/main\n"

            def fake_req(method, path, payload=None):
                if method == "POST" and path.endswith("/deploys"):
                    self.assertEqual(payload, {"commitId": FAKE_COMMIT_1})
                    return {"id": "dep-live", "status": "build_in_progress"}
                if "/deploys/dep-live" in path:
                    return {"id": "dep-live", "status": "live"}
                if path == f"/services/{FAKE_SERVICE_ID}":
                    return {"serviceDetails": {"url": FAKE_URL}}
                return []

            with (
                patch.dict(os.environ, {"RENDER_API_KEY": FAKE_KEY}),
                patch("loom.deploy.render.RenderProvider._request", side_effect=fake_req),
                patch("loom.ship.smoke_test", return_value=(True, "GET /api/health answered 200")),
            ):
                ok = Ship(orch).ship("render")

            self.assertTrue(ok)
            dep = orch.state.data["deployment"]
            self.assertEqual(dep["provider"], "render")
            self.assertEqual(dep["url"], FAKE_URL)
            self.assertEqual(dep["deployment_id"], "dep-live")
            self.assertEqual(dep["commit"], FAKE_COMMIT_1)
            self.assertTrue(dep["healthy"])


class TestHealthCheckAndAssets(unittest.TestCase):
    def test_slow_cold_start_passes_with_increasing_waits(self):
        waits = []
        responses = [
            urllib.error.URLError("connection refused"),
            urllib.error.HTTPError("https://x/api/health", 503, "starting", {}, None),
            fake_http_response(200, b'{"status":"ok"}', "application/json"),
        ]
        with patch("loom.deploy.urllib.request.urlopen", side_effect=responses):
            ok, msg = smoke_test(
                "https://my-api.onrender.com",
                paths=("/api/health",),
                delays=(2, 4, 8),
                require_body=True,
                sleeper=waits.append,
            )
        self.assertTrue(ok)
        self.assertEqual(msg, "GET /api/health answered 200")
        self.assertEqual(waits, [2, 4])

    def test_health_check_fails_on_500_or_wrong_body(self):
        with patch(
            "loom.deploy.urllib.request.urlopen",
            return_value=fake_http_response(200, b'{"status":"degraded"}', "application/json"),
        ):
            ok, msg = smoke_test(
                "https://my-api.onrender.com",
                paths=("/api/health",),
                attempts=1,
                require_body=True,
            )
        self.assertFalse(ok)
        self.assertIn("unexpected health body", msg)

        with patch(
            "loom.deploy.urllib.request.urlopen",
            side_effect=urllib.error.HTTPError("https://x/api/health", 500, "err", {}, None),
        ):
            ok, msg = smoke_test(
                "https://my-api.onrender.com",
                paths=("/api/health",),
                attempts=1,
                require_body=True,
            )
        self.assertFalse(ok)
        self.assertIn("500", msg)

    def test_asset_check_verifies_same_origin_scripts_and_styles(self):
        html = (
            '<html><head><link rel="stylesheet" href="/assets/app.css">'
            '<script src="/assets/app.js"></script>'
            '<script src="https://cdn.example.com/external.js"></script></head>'
            "<body><h1>Hi</h1></body></html>"
        )
        assets = extract_asset_urls("https://site.pages.dev/", html)
        self.assertEqual(
            assets,
            ["https://site.pages.dev/assets/app.css", "https://site.pages.dev/assets/app.js"],
        )

        # All 200 -> pass
        with patch(
            "loom.deploy.urllib.request.urlopen",
            side_effect=[
                fake_http_response(200, html.encode(), "text/html"),
                fake_http_response(200, b"body{}", "text/css"),
                fake_http_response(200, b"console.log(1)", "application/javascript"),
            ],
        ):
            ok, msg = smoke_test(
                "https://site.pages.dev",
                paths=("/",),
                attempts=1,
                check_assets=True,
                require_body=True,
            )
        self.assertTrue(ok)
        self.assertIn("2 assets ok", msg)

        # Missing asset (404) -> fail
        with patch(
            "loom.deploy.urllib.request.urlopen",
            side_effect=[
                fake_http_response(200, html.encode(), "text/html"),
                urllib.error.HTTPError(
                    "https://site.pages.dev/assets/app.css", 404, "no", {}, None
                ),
            ],
        ):
            ok, msg = smoke_test(
                "https://site.pages.dev",
                paths=("/",),
                attempts=1,
                check_assets=True,
                require_body=True,
            )
        self.assertFalse(ok)
        self.assertIn("404", msg)
