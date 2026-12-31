import json
import os
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from loom import deploy, tools
from loom.deploy import DeployError
from loom.deploy.pages import (
    WRANGLER_VERSION,
    PagesProvider,
    detect_app_name,
    scan_build_output,
    select_production_url,
)
from loom.io import InputOutput
from loom.orchestrator import Orchestrator
from loom.phases import PHASES_BY_KEY
from loom.project_report import ProjectReport
from loom.ship import Ship, parse_ship
from loom.utils import GitTemporaryDirectory
from loom.web.backend.project import timeline

FAKE_TOKEN = "cf_secret_token_value_1234567890"
FAKE_ACCOUNT = "cf_account_id_value_9876543210"
FAKE_UUID = "12345678-1234-4321-8765-1234567890ab"
FAKE_URL = "https://abc123.my-static-app.pages.dev"
PROD_URL = "https://my-static-app.pages.dev"


def make_static_project(root, name="my-static-app"):
    root = Path(root)
    (root / "package.json").write_text(
        json.dumps(
            {
                "name": name,
                "scripts": {"build": "echo built", "test": "echo ok"},
            }
        ),
        encoding="utf-8",
    )
    dist = root / "dist"
    dist.mkdir(exist_ok=True)
    (dist / "index.html").write_text("<!doctype html><h1>Hello</h1>", encoding="utf-8")
    (root / "loom-project").mkdir(exist_ok=True)
    (root / PHASES_BY_KEY["launch"].document).write_text("# Deployment\n", encoding="utf-8")
    return dist


def make_orchestrator(root, io=None, allow_deploy=False, stack="static-react"):
    coder = MagicMock()
    coder.root = root
    coder.io = io or InputOutput(yes=None, pretty=False, fancy_input=False)
    coder.repo = None
    coder.project_settings = dict(allow_deploy=allow_deploy)
    coder.permissions = MagicMock(mode="ask")
    coder.total_cost = 0.0
    coder.total_tokens_sent = 0
    coder.total_tokens_received = 0
    coder.loom_commit_hashes = set()
    orch = Orchestrator(coder)
    orch.new_project("A static site")
    orch.state.data["stack"] = dict(name=stack, template=stack)
    for key in ("idea", "planning", "design", "building", "testing", "launch"):
        orch.state.start(key)
        orch.state.finish(key)
        if key != "launch":
            orch.state.approve(key)
    orch.state.save()
    return orch


class TestPagesProviderAndSecurity(unittest.TestCase):
    def test_parse_ship_accepts_pages_and_suggests_pages_for_static_stacks(self):
        self.assertEqual(parse_ship("pages"), ("pages", False, False))
        self.assertEqual(parse_ship("pages --pr"), ("pages", True, False))
        with GitTemporaryDirectory() as root:
            orch = make_orchestrator(root, stack="static-react")
            self.assertEqual(Ship(orch).suggested_provider(), "pages")
            orch.state.data["stack"] = dict(name="static-html", template=None)
            self.assertEqual(Ship(orch).suggested_provider(), "pages")
            orch.state.data["stack"] = dict(name="fastapi-react", template="fastapi-react")
            self.assertEqual(Ship(orch).suggested_provider(), "render")
            orch.state.data["stack"] = dict(name="other", template=None)
            self.assertEqual(Ship(orch).suggested_provider(), "fly")

    def test_scrub_env_removes_cloudflare_tokens_from_bash_tool(self):
        with patch.dict(
            os.environ,
            {
                "CLOUDFLARE_API_TOKEN": FAKE_TOKEN,
                "CLOUDFLARE_ACCOUNT_ID": FAKE_ACCOUNT,
                "SAFE_VAR": "visible",
            },
        ):
            scrubbed = tools.scrub_env()
            self.assertNotIn("CLOUDFLARE_API_TOKEN", scrubbed)
            self.assertNotIn("CLOUDFLARE_ACCOUNT_ID", scrubbed)
            self.assertEqual(scrubbed.get("SAFE_VAR"), "visible")

    def test_missing_node_or_tokens_stop_before_upload(self):
        provider = PagesProvider("my-app")
        with (
            patch.dict(os.environ, {}, clear=True),
            patch("loom.deploy.pages.find_cli", return_value=None),
        ):
            missing = provider.missing()
            self.assertTrue(any("Node.js" in m for m in missing))
            self.assertTrue(any("CLOUDFLARE_API_TOKEN" in m for m in missing))
            self.assertTrue(any("CLOUDFLARE_ACCOUNT_ID" in m for m in missing))

        with (
            patch.dict(os.environ, {"CLOUDFLARE_API_TOKEN": FAKE_TOKEN}, clear=True),
            patch("loom.deploy.pages.find_cli", return_value="/usr/bin/node"),
        ):
            missing = provider.missing()
            self.assertEqual(len(missing), 1)
            self.assertIn("CLOUDFLARE_ACCOUNT_ID", missing[0])

    def test_planted_env_key_git_and_loom_files_block_deploy(self):
        for bad_rel in (
            ".env",
            ".env.local",
            "assets/id_rsa",
            "cert.pem",
            "private.key",
            "credentials.json",
            ".git/config",
            ".loom/memory/project.db",
        ):
            with GitTemporaryDirectory() as root:
                dist = make_static_project(root)
                target = dist / bad_rel
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text("secret=1", encoding="utf-8")
                problems = scan_build_output(dist)
                self.assertTrue(problems, f"{bad_rel} should be blocked")
                provider = PagesProvider("my-static-app")
                with self.assertRaises(DeployError):
                    provider.deploy(root)

    def test_secret_string_in_build_output_blocks_without_leaking_value(self):
        with GitTemporaryDirectory() as root:
            dist = make_static_project(root)
            fake_anthropic = "sk-ant-" + "A" * 28
            (dist / "app.js").write_text(
                f'const k = "{fake_anthropic}"; const cf = "{FAKE_TOKEN}";',
                encoding="utf-8",
            )
            with patch.dict(os.environ, {"CLOUDFLARE_API_TOKEN": FAKE_TOKEN}):
                problems = scan_build_output(dist)
            joined = "\n".join(problems)
            self.assertIn("Anthropic API key", joined)
            self.assertIn("CLOUDFLARE_API_TOKEN", joined)
            self.assertNotIn(fake_anthropic, joined)
            self.assertNotIn(FAKE_TOKEN, joined)

    def test_deploy_creates_project_uploads_pinned_wrangler_and_redacts_errors(self):
        with GitTemporaryDirectory() as root:
            make_static_project(root)
            calls = []

            def fake_run_cli(args, cwd=None, timeout=900):
                calls.append(args)
                if "create" in args:
                    return 0, "Created project my-static-app"
                return 0, f"Deployment ID: {FAKE_UUID}\nSuccess! Take a peek at {FAKE_URL}"

            with (
                patch.dict(
                    os.environ,
                    {
                        "CLOUDFLARE_API_TOKEN": FAKE_TOKEN,
                        "CLOUDFLARE_ACCOUNT_ID": FAKE_ACCOUNT,
                    },
                ),
                patch("loom.deploy.pages.find_cli", return_value="/usr/local/bin/npx"),
                patch("loom.deploy.pages.run_cli", side_effect=fake_run_cli),
            ):
                provider = deploy.get_provider("pages", app="my-static-app")
                url = provider.deploy(root)

            self.assertEqual(url, PROD_URL)
            self.assertEqual(provider.last_deployment_id, FAKE_UUID)
            self.assertEqual(calls[0][:3], ["npx", "--yes", f"wrangler@{WRANGLER_VERSION}"])
            self.assertIn("create", calls[0])
            self.assertIn("deploy", calls[1])
            self.assertIn("--branch=main", calls[1])

            # Ensure error messages never leak tokens
            with (
                patch.dict(
                    os.environ,
                    {
                        "CLOUDFLARE_API_TOKEN": FAKE_TOKEN,
                        "CLOUDFLARE_ACCOUNT_ID": FAKE_ACCOUNT,
                    },
                ),
                patch("loom.deploy.pages.find_cli", return_value="/usr/local/bin/npx"),
                patch(
                    "loom.deploy.pages.run_cli",
                    return_value=(1, f"auth error with {FAKE_TOKEN} in {FAKE_ACCOUNT}"),
                ),
            ):
                with self.assertRaises(DeployError) as ctx:
                    PagesProvider("my-static-app").deploy(root)
                self.assertNotIn(FAKE_TOKEN, str(ctx.exception))
                self.assertNotIn(FAKE_ACCOUNT, str(ctx.exception))
                self.assertIn("[REDACTED]", str(ctx.exception))

    def test_ship_pages_records_url_id_commit_and_time_in_dashboard_and_report(self):
        with GitTemporaryDirectory() as root:
            make_static_project(root)
            io = InputOutput(yes=None, pretty=False, fancy_input=False)
            io.prompt_ask = MagicMock(return_value="my-static-app")
            io.tool_output = MagicMock()
            io.tool_error = MagicMock()
            orch = make_orchestrator(root, io=io, stack="static-react")
            orch.run_tests = MagicMock(return_value=(True, "ok"))

            def fake_run_cli(args, cwd=None, timeout=900):
                if "create" in args:
                    return 0, "Project already exists"
                return 0, f"Deployment {FAKE_UUID} live at {FAKE_URL}"

            with (
                patch.dict(
                    os.environ,
                    {
                        "CLOUDFLARE_API_TOKEN": FAKE_TOKEN,
                        "CLOUDFLARE_ACCOUNT_ID": FAKE_ACCOUNT,
                    },
                ),
                patch("loom.deploy.pages.find_cli", return_value="/usr/local/bin/node"),
                patch("loom.deploy.pages.run_cli", side_effect=fake_run_cli),
                patch("loom.ship.smoke_test", return_value=(True, "GET / answered 200")),
            ):
                ok = Ship(orch).ship("pages")

            self.assertTrue(ok)
            dep = orch.state.data["deployment"]
            self.assertEqual(dep["provider"], "pages")
            self.assertEqual(dep["url"], PROD_URL)
            self.assertEqual(dep["deployment_id"], FAKE_UUID)
            self.assertTrue(dep["time"])
            self.assertTrue(dep["healthy"])

            # Verify dashboard timeline exposes url + deployment_id
            dash = timeline(root)
            self.assertEqual(dash["deployment"]["url"], PROD_URL)
            self.assertEqual(dash["deployment"]["deployment_id"], FAKE_UUID)

            # Verify report includes url + id + never leaks token
            report_md = ProjectReport(root, orch.state, orch.memory.decisions()).markdown()
            self.assertIn(PROD_URL, report_md)
            self.assertIn(FAKE_UUID, report_md)
            self.assertNotIn(FAKE_TOKEN, report_md)

    def test_ship_pages_blocks_dirty_git_tree_and_unattended_without_flag(self):
        with GitTemporaryDirectory() as root:
            make_static_project(root)
            io = InputOutput(yes=True, pretty=False, fancy_input=False)
            io.tool_error = MagicMock()
            orch = make_orchestrator(root, io=io, allow_deploy=False, stack="static-react")
            # Refuses under --yes-always without --allow-deploy
            self.assertFalse(Ship(orch).ship("pages"))
            self.assertIn("--allow-deploy", io.tool_error.call_args[0][0])

            # Dirty git tree stops before upload
            orch.coder.repo = MagicMock()
            orch.coder.repo.repo.git.status.return_value = " M dist/index.html"
            orch.settings["allow_deploy"] = True
            with (
                patch.dict(
                    os.environ,
                    {
                        "CLOUDFLARE_API_TOKEN": FAKE_TOKEN,
                        "CLOUDFLARE_ACCOUNT_ID": FAKE_ACCOUNT,
                    },
                ),
                patch("loom.deploy.pages.find_cli", return_value="/usr/local/bin/node"),
                patch("loom.deploy.pages.run_cli") as mock_cli,
            ):
                self.assertFalse(Ship(orch).ship("pages"))
                mock_cli.assert_not_called()

    def test_select_production_url_and_generic_app_name(self):
        output = (
            "Deployment complete! Take a peek over at https://a1b2c3d4.app-dx3.pages.dev\n"
            "Deployment alias URL: https://master.app-dx3.pages.dev\n"
        )
        self.assertEqual(select_production_url(output, "app"), "https://app-dx3.pages.dev")
        self.assertEqual(
            select_production_url("No URL here", "my-demo"),
            "https://my-demo.pages.dev",
        )
        with GitTemporaryDirectory() as root:
            make_static_project(root, name="app")
            expected = Path(root).name.lower().replace("_", "-")
            self.assertEqual(detect_app_name(root), expected)

    def test_smoke_failure_uses_pages_logs_hint_not_npx_logs(self):
        with GitTemporaryDirectory() as root:
            make_static_project(root)
            io = InputOutput(yes=None, pretty=False, fancy_input=False)
            io.prompt_ask = MagicMock(return_value="my-static-app")
            io.tool_output = MagicMock()
            io.tool_error = MagicMock()
            orch = make_orchestrator(root, io=io, stack="static-react")
            orch.run_tests = MagicMock(return_value=(True, "ok"))

            def fake_run_cli(args, cwd=None, timeout=900):
                if "create" in args:
                    return 0, "Project already exists"
                return 0, f"Deployment {FAKE_UUID} live at https://master.my-static-app.pages.dev"

            with (
                patch.dict(
                    os.environ,
                    {
                        "CLOUDFLARE_API_TOKEN": FAKE_TOKEN,
                        "CLOUDFLARE_ACCOUNT_ID": FAKE_ACCOUNT,
                    },
                ),
                patch("loom.deploy.pages.find_cli", return_value="/usr/local/bin/node"),
                patch("loom.deploy.pages.run_cli", side_effect=fake_run_cli),
                patch("loom.ship.smoke_test", return_value=(False, "GET / failed: SSL error")),
            ):
                Ship(orch).ship("pages")

            err = " ".join(str(call.args[0]) for call in io.tool_error.call_args_list)
            self.assertIn("Cloudflare Pages dashboard -> Deployments", err)
            self.assertNotIn("npx logs", err)

    def test_smoke_test_uses_verified_ssl_context(self):
        fake_resp = MagicMock()
        fake_resp.status = 200
        fake_resp.__enter__.return_value = fake_resp
        fake_resp.__exit__.return_value = False
        with patch("loom.deploy.urllib.request.urlopen", return_value=fake_resp) as mock_open:
            ok, msg = deploy.smoke_test("https://example.pages.dev", paths=("/",), attempts=1)
        self.assertTrue(ok)
        self.assertEqual(msg, "GET / answered 200")
        ctx = mock_open.call_args.kwargs.get("context")
        self.assertIsNotNone(ctx)
        self.assertTrue(ctx.check_hostname)
        self.assertEqual(ctx.verify_mode.name, "CERT_REQUIRED")
