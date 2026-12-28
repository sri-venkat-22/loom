import json
import unittest
from pathlib import Path
from unittest.mock import MagicMock

import httpx

from loom import design_choice
from loom.io import InputOutput
from loom.orchestrator import Orchestrator
from loom.phases import DESIGN_DOC, DESIGNS_DIR, PHASES_BY_KEY
from loom.utils import GitTemporaryDirectory


def make_coder(root, io=None):
    coder = MagicMock()
    coder.root = root
    coder.io = io or InputOutput(yes=True, pretty=False, fancy_input=False)
    coder.repo = None
    coder.mcp = None
    coder.project_settings = dict(stack_advisor=True, design_choice=True)
    coder.main_model = MagicMock()
    coder.main_model.name = "fake/model"
    coder.main_model.extra_params = {}
    coder.main_model.info = {"supports_function_calling": True}
    return coder


def fake_html_variants_json(count=2, include_script=False):
    script = "<script>window.parent.hacked = true;</script>" if include_script else ""
    return json.dumps(
        {
            "variants": [
                {
                    "id": f"variant-{i + 1}",
                    "title": f"Style {i + 1}",
                    "style": f"Clean direction {i + 1}",
                    "notes": f"Palette {i + 1}",
                    "html": (
                        f"<!doctype html><html><body>{script}<h1>Mock {i + 1}</h1></body></html>"
                    ),
                }
                for i in range(count)
            ]
        }
    )


def fake_secondary_json():
    return json.dumps(
        {
            "design_md": "# Design Specification\n\n## Colors\n- Primary: #38bdf8\n",
            "screens": [
                {
                    "id": "settings",
                    "title": "Settings",
                    "notes": "User preferences",
                    "html": "<!doctype html><html><body><h1>Settings</h1></body></html>",
                }
            ],
        }
    )


class FakeStitchServer:
    def __init__(self, fail=None):
        self.fail = fail
        self.calls = 0

    def call_tool(self, name, args):
        self.calls += 1
        if self.fail:
            raise RuntimeError(self.fail)
        return {
            "structuredContent": {
                "name": f"projects/p1/screens/s{self.calls}",
                "projectId": "p1",
                "title": f"Stitch Screen {self.calls}",
                "htmlCode": {"downloadUrl": f"https://example.test/screen-{self.calls}.html"},
                "screenshot": {"downloadUrl": f"https://example.test/screen-{self.calls}.png"},
            }
        }


def fake_transport():
    def handler(request):
        if request.url.path.endswith(".html"):
            return httpx.Response(200, text="<!doctype html><html><body>Stitch</body></html>")
        if request.url.path.endswith(".png"):
            return httpx.Response(200, content=b"\x89PNG\r\n\x1a\nfake")
        return httpx.Response(404)

    return httpx.MockTransport(handler)


class TestDesignChoiceSafetyAndSkip(unittest.TestCase):
    def test_rejects_traversal_and_unsafe_ids(self):
        with GitTemporaryDirectory() as root:
            for bad in ("../evil", "../../etc/passwd", "a/b", "a\\b", ".hidden", "", "a\x00b"):
                with self.assertRaises(design_choice.DesignChoiceError):
                    design_choice.design_dir(root, bad)

            ok = design_choice.design_dir(root, "variant-1")
            self.assertEqual(ok.resolve().parent, (Path(root) / DESIGNS_DIR).resolve())

    def test_skips_cli_and_ml_pipeline_projects(self):
        with GitTemporaryDirectory() as root:
            for stack in ("python-cli", "node-cli", "ml-pipeline"):
                orch = Orchestrator(make_coder(root))
                orch.new_project("Tool idea")
                orch.set_stack(stack)
                self.assertTrue(design_choice.should_skip(orch.state, orch.stack_doc_text()))
                self.assertTrue(orch.choose_design())
                self.assertTrue(orch.state.data["design_choice"].get("skipped"))

    def test_clamps_variant_count_default_2_max_3(self):
        self.assertEqual(design_choice.clamp_variants(None), 2)
        self.assertEqual(design_choice.clamp_variants(0), 1)
        self.assertEqual(design_choice.clamp_variants(2), 2)
        self.assertEqual(design_choice.clamp_variants(3), 3)
        self.assertEqual(design_choice.clamp_variants(10), 3)


class TestStitchAndFallback(unittest.TestCase):
    def test_mocked_stitch_saves_variants_with_screenshot_html_and_notes(self):
        with GitTemporaryDirectory() as root:
            server = FakeStitchServer()
            brief = design_choice.build_design_brief("Habit tracker web app")
            saved = design_choice.generate_stitch_variants(
                server, brief, count=5, root=root, transport=fake_transport()
            )
            # Clamped to MAX_VARIANTS = 3
            self.assertEqual(len(saved), 3)
            self.assertEqual(server.calls, 3)
            for item in saved:
                folder = Path(root) / DESIGNS_DIR / item["id"]
                self.assertTrue((folder / "index.html").is_file())
                self.assertTrue((folder / "screenshot.png").is_file())
                self.assertTrue((folder / "notes.md").is_file())
                self.assertTrue((folder / "meta.json").is_file())
                self.assertEqual(item["source"], "stitch")

    def test_stitch_timeout_auth_and_quota_trigger_html_fallback(self):
        for err_msg in (
            "timeout waiting for Stitch",
            "401 Unauthorized: invalid API key",
            "429 quota exceeded for today",
        ):
            with GitTemporaryDirectory() as root:
                io = InputOutput(yes=None, pretty=False, fancy_input=False)
                io.choice_ask = MagicMock(return_value="1 variant-1")
                orch = Orchestrator(make_coder(root, io))
                orch.new_project("To-do app")
                orch.set_stack("static-react")
                calls = iter([fake_html_variants_json(2), fake_secondary_json()])
                ok = orch.choose_design(
                    server=FakeStitchServer(fail=err_msg),
                    call_model=lambda _msgs: next(calls),
                )
                self.assertTrue(ok)
                self.assertEqual(orch.state.data["design_choice"]["source"], "html-fallback")
                self.assertTrue((Path(root) / DESIGN_DOC).is_file())

    def test_restart_reuses_saved_variants_without_spending_quota(self):
        with GitTemporaryDirectory() as root:
            server = FakeStitchServer()
            brief = design_choice.build_design_brief("To-do app")
            design_choice.generate_stitch_variants(
                server, brief, count=2, root=root, transport=fake_transport()
            )
            self.assertEqual(server.calls, 2)

            # Simulate restart: fresh Orchestrator with a failing Stitch server
            io = InputOutput(yes=None, pretty=False, fancy_input=False)
            io.choice_ask = MagicMock(return_value="2 variant-2")
            orch = Orchestrator(make_coder(root, io))
            orch.new_project("To-do app")
            orch.set_stack("static-react")
            # Re-seed variants (new_project doesn't delete loom-project/designs/)
            dead_server = FakeStitchServer(fail="should not be called")
            ok = orch.choose_design(
                server=dead_server,
                call_model=lambda _msgs: fake_secondary_json(),
            )
            self.assertTrue(ok)
            self.assertEqual(dead_server.calls, 0)
            self.assertEqual(orch.state.data["design_choice"]["selected"], "variant-2")
            # Verify Building receives DESIGN.md
            msg = orch.task_message(PHASES_BY_KEY["building"])
            self.assertIn(DESIGN_DOC, msg)
            self.assertIn("#38bdf8", msg)

    def test_one_round_of_change_this_regenerates_variants(self):
        with GitTemporaryDirectory() as root:
            io = InputOutput(yes=None, pretty=False, fancy_input=False)
            io.choice_ask = MagicMock(side_effect=["change this", "1 variant-1"])
            io.prompt_ask = MagicMock(return_value="Warmer colors and larger hero button")
            orch = Orchestrator(make_coder(root, io))
            orch.new_project("Portfolio site")
            orch.set_stack("static-react")

            replies = iter(
                [
                    fake_html_variants_json(2),
                    fake_html_variants_json(2),
                    fake_secondary_json(),
                ]
            )
            ok = orch.choose_design(call_model=lambda _msgs: next(replies))
            self.assertTrue(ok)
            self.assertTrue(orch.state.data["design_choice"]["revised"])
            self.assertTrue((Path(root) / DESIGN_DOC).is_file())
            self.assertTrue(
                (Path(root) / DESIGNS_DIR / "variant-1" / "screens" / "settings.html").is_file()
            )

    def test_raw_html_mockups_handle_css_quotes_and_fences(self):
        with GitTemporaryDirectory() as root:
            brief = design_choice.build_design_brief("To-do app")
            replies = iter(
                [
                    (
                        "```html\n<!-- TITLE: Crisp Light -->\n<!-- STYLE: Minimalist light"
                        " -->\n<!-- NOTES: High contrast sky blue -->\n<!doctype"
                        ' html><html><head><style>body{font-family:"Segoe'
                        ' UI",sans-serif;}</style></head><body><h1>Tasks</h1></body></html>\n```'
                    ),
                    (
                        "<!-- TITLE: Slate Dark -->\n<!-- STYLE: Modern dark workspace -->\n<!--"
                        "NOTES: Indigo accents -->\n"
                        "<!doctype html><html><head>"
                        "<style>body{background:#0f172a;color:#fff;}</style></head>"
                        "<body><h1>Tasks Dark</h1></body></html>"
                    ),
                ]
            )
            saved = design_choice.generate_html_variants(
                None, brief, count=2, root=root, call_model=lambda _msgs: next(replies)
            )
            self.assertEqual(len(saved), 2)
            self.assertEqual(saved[0]["title"], "Crisp Light")
            self.assertEqual(saved[0]["style"], "Minimalist light")
            self.assertIn('"Segoe UI"', saved[0]["html"])
            self.assertEqual(saved[1]["title"], "Slate Dark")
            self.assertEqual(saved[1]["id"], "variant-2")
