import re
import threading
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from loom import design_choice
from loom.phases import DESIGN_DOC
from loom.utils import GitTemporaryDirectory
from loom.web.backend.app import create_app
from loom.web.backend.session import WebSession
from loom.web.backend.webio import WebIO

ROOT = Path(__file__).resolve().parents[2]


class TestDesignPickerWeb(unittest.TestCase):
    def test_design_picker_uses_strict_empty_sandbox_iframe(self):
        src = (
            ROOT / "loom" / "web" / "frontend" / "src" / "components" / "DesignPicker.tsx"
        ).read_text(encoding="utf-8")
        self.assertIn('sandbox=""', src)
        # Ensure we never enable scripts or same-origin inside preview iframes
        self.assertIsNone(re.search(r"<iframe[^>]*allow-scripts", src))
        self.assertIsNone(re.search(r"<iframe[^>]*allow-same-origin", src))

    def test_design_html_endpoint_sends_strict_csp_and_blocks_traversal(self):
        with GitTemporaryDirectory() as root:
            session = WebSession(interrupt=lambda: None)
            io = WebIO(pretty=False, session=session)
            io.root = root
            design_choice.save_variant(
                root,
                dict(
                    id="variant-1",
                    title="Safe",
                    style="Light",
                    notes="Test",
                    html="<!doctype html><html><script>alert(1)</script><body>Hi</body></html>",
                ),
                source="html-fallback",
            )
            client = TestClient(
                create_app(session, allowed_hosts=["localhost"], io=io),
                base_url="http://localhost",
            )
            resp = client.get("/api/designs/variant-1/html")
            self.assertEqual(resp.status_code, 200)
            csp = resp.headers.get("content-security-policy", "")
            self.assertIn("sandbox", csp)
            self.assertIn("default-src 'none'", csp)
            self.assertNotIn("script-src", csp)

            bad = client.get("/api/designs/..%2F..%2Fetc%2Fpasswd/html")
            self.assertIn(bad.status_code, (400, 404))

    def test_design_ask_emits_picker_and_splits_change_feedback(self):
        session = WebSession(interrupt=lambda: None)
        session.started = True
        io = WebIO(pretty=False, session=session)
        brief = design_choice.build_design_brief("To-do app")
        variants = [
            dict(
                id="variant-1",
                title="Light",
                style="Minimal",
                notes="Crisp",
                source="html-fallback",
                html="<h1>A</h1>",
                html_path="loom-project/designs/variant-1/index.html",
                notes_path="loom-project/designs/variant-1/notes.md",
                screenshot_path=None,
            ),
            dict(
                id="variant-2",
                title="Dark",
                style="Slate",
                notes="Calm",
                source="html-fallback",
                html="<h1>B</h1>",
                html_path="loom-project/designs/variant-2/index.html",
                notes_path="loom-project/designs/variant-2/notes.md",
                screenshot_path=None,
            ),
        ]

        result = []

        def ask_thread():
            result.append(design_choice.ask_design_choice(io, variants, brief, "html-fallback"))

        thread = threading.Thread(target=ask_thread)
        thread.start()

        ask_msg = None
        for _ in range(100):
            asks = [m for m in session.history if m["type"] == "ask"]
            if asks:
                ask_msg = asks[0]
                break
            threading.Event().wait(0.02)

        self.assertIsNotNone(ask_msg)
        self.assertEqual(ask_msg["kind"], "design")
        self.assertEqual(len(ask_msg["design"]["variants"]), 2)
        session.answer(ask_msg["ask_id"], "change this\nUse warmer tones")
        thread.join(5)
        self.assertEqual(result, [(None, "Use warmer tones")])

    def test_api_serves_design_md(self):
        with GitTemporaryDirectory() as root:
            session = WebSession(interrupt=lambda: None)
            io = WebIO(pretty=False, session=session)
            io.root = root
            path = Path(root) / DESIGN_DOC
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("# Design Specification\n\nAccent: #7C5CFF\n", encoding="utf-8")
            client = TestClient(
                create_app(session, allowed_hosts=["localhost"], io=io),
                base_url="http://localhost",
            )
            resp = client.get(f"/api/file?path={DESIGN_DOC}")
            self.assertEqual(resp.status_code, 200)
            self.assertIn("#7C5CFF", resp.json()["text"])
