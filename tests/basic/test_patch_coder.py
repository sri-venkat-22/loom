import shutil
import unittest
from pathlib import Path

import git

from loom.coders import Coder
from loom.io import InputOutput
from loom.models import Model
from loom.utils import GitTemporaryDirectory


def patch_text(body):
    return f"*** Begin Patch\n{body}\n*** End Patch\n"


class TestPatchCoder(unittest.TestCase):
    def setUp(self):
        self.model = Model("gpt-4.1")

    def make_coder(self, io, **kwargs):
        repo = git.Repo()
        Path("a.py").write_text("x = 1\n")
        repo.git.add("a.py")
        repo.git.commit("-m", "init")
        return Coder.create(self.model, "patch", io=io, fnames=["a.py"], **kwargs)

    def test_a_move_out_of_the_project_needs_an_explicit_yes(self):
        with GitTemporaryDirectory() as tmp:
            outside = Path(tmp).parent / (Path(tmp).name + "-outside")
            self.addCleanup(shutil.rmtree, outside, ignore_errors=True)
            outside.mkdir()
            target = outside / "rc"
            # --yes-always answers the usual questions, but not this one
            coder = self.make_coder(InputOutput(yes=True))
            coder.partial_response_content = patch_text(
                f"*** Update File: a.py\n*** Move to: {target}\n@@\n-x = 1\n+x = 2"
            )

            coder.apply_updates()

            self.assertFalse(target.exists())
            self.assertEqual(Path("a.py").read_text(), "x = 1\n")

    def test_a_move_inside_the_project_still_works(self):
        with GitTemporaryDirectory():
            coder = self.make_coder(InputOutput(yes=True))
            coder.partial_response_content = patch_text(
                "*** Update File: a.py\n*** Move to: b.py\n@@\n-x = 1\n+x = 2"
            )

            coder.apply_updates()

            self.assertEqual(Path("b.py").read_text(), "x = 2\n")
            self.assertFalse(Path("a.py").exists())

    def test_an_update_keeps_form_feeds_and_other_line_separators(self):
        # str.splitlines() splits at these too, and rejoining with \n turned them into newlines
        with GitTemporaryDirectory():
            coder = self.make_coder(InputOutput(yes=True))
            Path("a.py").write_text("x = 1\n\x0c\ny = '\u2028'\n")
            coder.partial_response_content = patch_text("*** Update File: a.py\n@@\n-x = 1\n+x = 2")

            coder.apply_updates()

            self.assertEqual(Path("a.py").read_text(), "x = 2\n\x0c\ny = '\u2028'\n")

    def test_dry_run_neither_deletes_nor_moves(self):
        with GitTemporaryDirectory():
            coder = self.make_coder(InputOutput(yes=True, dry_run=True), dry_run=True)
            coder.partial_response_content = patch_text(
                "*** Update File: a.py\n*** Move to: b.py\n@@\n-x = 1\n+x = 2"
            )
            coder.apply_updates()
            coder.partial_response_content = patch_text("*** Delete File: a.py")
            coder.apply_updates()

            self.assertEqual(Path("a.py").read_text(), "x = 1\n")
            self.assertFalse(Path("b.py").exists())


if __name__ == "__main__":
    unittest.main()
