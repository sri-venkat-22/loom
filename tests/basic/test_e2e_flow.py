"""Mocked end-to-end tests covering Phase 2–6 flows (no live services or keys)."""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from loom.design_choice import generate_stitch_variants, should_skip
from loom.io import InputOutput
from loom.memory import ProjectDB
from loom.orchestrator import Orchestrator, ProjectState
from loom.phases import PHASES
from loom.ship import Ship
from loom.stack_advisor import load_catalog
from loom.usage import record_deploy_usage, record_stitch_usage, summarize_usage
from loom.utils import GitTemporaryDirectory


def _make_orchestrator(root, io=None, stack_name="static-react", template_name="static-react"):
    coder = MagicMock()
    coder.root = root
    coder.io = io or InputOutput(yes=None, pretty=False, fancy_input=False)
    coder.repo = None
    coder.project_settings = dict(allow_deploy=False)
    coder.permissions = MagicMock(mode="ask")
    coder.total_cost = 0.0
    coder.total_tokens_sent = 0
    coder.total_tokens_received = 0
    coder.loom_commit_hashes = set()
    orch = Orchestrator(coder)
    orch.new_project("End-to-end mocked app")
    orch.state.data["stack"] = dict(name=stack_name, template=template_name)
    orch.state.save()
    return orch


class TestEndToEndFlows(unittest.TestCase):
    def test_static_site_full_flow_idea_to_live_url_mocked(self):
        with GitTemporaryDirectory() as root, tempfile.TemporaryDirectory() as usage_tmp:
            usage_db = Path(usage_tmp) / "usage.db"
            io = InputOutput(yes=None, pretty=False, fancy_input=False)
            io.prompt_ask = MagicMock(return_value="e2e-static-site")
            io.tool_output = MagicMock()
            io.tool_error = MagicMock()
            orch = _make_orchestrator(root, io=io, stack_name="static-react")
            orch.run_tests = MagicMock(return_value=(True, "ok"))

            # Confirm stack exists in catalog and design is NOT skipped for static-react
            catalog = {entry["name"]: entry for entry in load_catalog()}
            self.assertIn("static-react", catalog)
            self.assertFalse(should_skip(orch.state))

            # Walk all six phases through running -> review -> approved
            for phase in PHASES:
                orch.state.start(phase.key)
                orch.state.finish(phase.key)
                if phase.key != "launch":
                    orch.state.approve(phase.key)
            orch.state.save()

            # Build minimal static output
            root_path = Path(root)
            (root_path / "package.json").write_text(
                json.dumps({"name": "e2e-static-site", "scripts": {"build": "echo ok"}}),
                encoding="utf-8",
            )
            dist = root_path / "dist"
            dist.mkdir()
            (dist / "index.html").write_text("<!doctype html><h1>Live</h1>", encoding="utf-8")
            (root_path / "loom-project").mkdir(exist_ok=True)
            (root_path / "loom-project" / "6-deployment.md").write_text(
                "# Deploy\n", encoding="utf-8"
            )

            fake_uuid = "11111111-2222-3333-4444-555555555555"

            def fake_run_cli(args, cwd=None, timeout=900):
                if "create" in args:
                    return 0, "Project created"
                return 0, f"ID {fake_uuid}\nhttps://abc123.e2e-static-site.pages.dev"

            with (
                patch.dict(
                    os.environ,
                    {
                        "CLOUDFLARE_API_TOKEN": "cf_tok_mock_123456",
                        "CLOUDFLARE_ACCOUNT_ID": "cf_acc_mock_123456",
                    },
                ),
                patch("loom.deploy.pages.find_cli", return_value="/usr/local/bin/node"),
                patch("loom.deploy.pages.run_cli", side_effect=fake_run_cli),
                patch("loom.ship.smoke_test", return_value=(True, "GET / answered 200")),
                patch("loom.usage.default_db_path", return_value=usage_db),
            ):
                ok = Ship(orch).ship("pages")
                record_stitch_usage(generations=2, db_path=usage_db)
                record_deploy_usage("pages", deploys=0, db_path=usage_db)

            self.assertTrue(ok)
            dep = orch.state.data["deployment"]
            self.assertEqual(dep["provider"], "pages")
            self.assertEqual(dep["url"], "https://e2e-static-site.pages.dev")
            self.assertTrue(dep["healthy"])

            summary = summarize_usage(db_path=usage_db)
            self.assertEqual(summary["stitch"]["month_generations"], 2)
            pages = next(d for d in summary["deploys"] if d["target"] == "pages")
            self.assertEqual(pages["month_deploys"], 1)

    def test_cli_project_skips_design_choice(self):
        with GitTemporaryDirectory() as root:
            cli_orch = _make_orchestrator(root, stack_name="python-cli", template_name="python-cli")
            self.assertTrue(should_skip(cli_orch.state))
            cli_orch.state.data["stack"] = dict(name="ml-pipeline", template="ml-pipeline")
            self.assertTrue(should_skip(cli_orch.state))

    def test_interrupt_and_resume_at_every_approval_point(self):
        with GitTemporaryDirectory() as root:
            orch = _make_orchestrator(root)
            db = ProjectDB(root)
            for phase in PHASES:
                orch.state.start(phase.key)
                orch.state.finish(phase.key)
                orch.state.save()

                # Simulate closing and resuming session from SQLite
                reloaded = ProjectState.load(root, db)
                self.assertEqual(reloaded.status(phase.key), "review")
                self.assertEqual(reloaded.current.key, phase.key)

                reloaded.approve(phase.key)
                reloaded.save()
                orch.state = ProjectState.load(root, db)
                self.assertEqual(orch.state.status(phase.key), "approved")

            self.assertTrue(orch.state.complete)

    def test_missing_stitch_key_deploy_tokens_and_offline_smoke(self):
        with GitTemporaryDirectory() as root:
            # 1) Missing Stitch server raises StitchFallbackNeeded cleanly
            from loom.design_choice import StitchFallbackNeeded

            with self.assertRaises(StitchFallbackNeeded):
                generate_stitch_variants(
                    None,
                    brief=dict(
                        main_screen="Home",
                        devices="desktop",
                        tone="clean",
                        colors="slate",
                    ),
                    count=2,
                    root=root,
                )

            # 2) Missing Cloudflare tokens stop before upload with clear next steps
            io = InputOutput(yes=None, pretty=False, fancy_input=False)
            io.tool_error = MagicMock()
            orch = _make_orchestrator(root, io=io, stack_name="static-react")
            for phase in PHASES:
                orch.state.start(phase.key)
                orch.state.finish(phase.key)
                if phase.key != "launch":
                    orch.state.approve(phase.key)
            orch.state.save()
            with (
                patch.dict(os.environ, {}, clear=True),
                patch("loom.deploy.pages.find_cli", return_value="/usr/local/bin/node"),
                patch("loom.deploy.pages.run_cli") as mock_cli,
            ):
                ok = Ship(orch).ship("pages")
            self.assertFalse(ok)
            mock_cli.assert_not_called()
            err = " ".join(str(c.args[0]) for c in io.tool_error.call_args_list)
            self.assertIn("CLOUDFLARE_API_TOKEN", err)
            self.assertIn("CLOUDFLARE_ACCOUNT_ID", err)

            # 3) No internet during smoke test fails cleanly with clear reason
            import urllib.error

            from loom.deploy import smoke_test

            with patch(
                "loom.deploy.urllib.request.urlopen",
                side_effect=urllib.error.URLError("Network is unreachable"),
            ):
                ok, reason = smoke_test("https://example.pages.dev", paths=("/",), attempts=1)
            self.assertFalse(ok)
            self.assertIn("Network is unreachable", reason)
