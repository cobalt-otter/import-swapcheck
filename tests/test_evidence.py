"""Exercise filesystem identity and incomplete RECORDs via the public CLI."""

import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


CLI = Path(__file__).resolve().parents[1] / "import_swapcheck.py"
SOURCE = b"x=1\n"
CLAIM = b"widget.py,sha256=mHUu4o1UhL3CgU-3CttqCy-zH2qbjueugf0vyc8wCzs,4\n"


class EvidenceTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.project = self.root / "project"
        self.left = self.root / "left"
        self.right = self.root / "right"
        for root in (self.project, self.left, self.right):
            root.mkdir()
            (root / "widget.py").write_bytes(SOURCE)
        for site in (self.left, self.right):
            dist = site / "quiz-1.0.dist-info"
            dist.mkdir()
            (dist / "RECORD").write_bytes(CLAIM)

    def receipt(self, project=None):
        proc = subprocess.run(
            [sys.executable, "-I", "-S", "-B", CLI, "--json",
             "--left", project or self.project, self.left,
             "--right", self.project, self.right, "widget"],
            cwd=self.root, capture_output=True, text=True, timeout=10,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stderr, "")
        self.assertNotIn(str(self.root), proc.stdout)
        result = json.loads(proc.stdout)
        row = result["results"][0]
        self.assertEqual(row["status"], "same")
        self.assertIs(row["project_swap_matches_right"], True)
        self.assertIs(row["site_swap_matches_right"], True)
        self.assertEqual(row["installed"]["right"], "match")
        self.assertEqual(result["warnings"]["right"], [])
        return row, result["warnings"]["left"]

    def test_utf8_bom_does_not_hide_first_record_claim(self):
        record = self.left / "quiz-1.0.dist-info" / "RECORD"
        for claim in (CLAIM, CLAIM.replace(b"widget.py", b'"widget.py"')):
            with self.subTest(claim=claim):
                record.write_bytes(b"\xef\xbb\xbf" + claim)
                row, warnings = self.receipt()
                self.assertEqual(row["installed"]["left"], "match")
                self.assertEqual(warnings, [])

    def test_alias_does_not_hide_a_second_copy(self):
        alias = self.root / "alias"
        alias.symlink_to(self.left, target_is_directory=True)
        for project in (self.left, alias):
            with self.subTest(project=project.name):
                row, warnings = self.receipt(project)
                self.assertEqual(row["shadowed"], {"left": False, "right": True})
                self.assertEqual(row["installed"]["left"], "match")
                self.assertIs(row["installed"]["same_release"], True)
                self.assertEqual(warnings, [])

    def test_incomplete_record_prevents_a_unique_match(self):
        extra = self.left / "extra-2.0.dist-info"
        extra.mkdir()
        record = extra / "RECORD"
        for body in (None, b"", b"\xef\xbb\xbf", b",,\n", b"a\x00b,,\n", b'"partial', b"lost,field\n"):
            with self.subTest(body=body):
                if body is not None:
                    record.write_bytes(body)
                row, warnings = self.receipt()
                self.assertEqual(row["installed"]["left"], "unknown")
                self.assertIsNone(row["installed"]["same_release"])
                self.assertEqual(warnings, ["RECORD-incomplete"])
                self.assertEqual(record.read_bytes() if record.exists() else None, body)

    def test_incomplete_scan_keeps_known_ambiguity(self):
        record = self.left / "quiz-1.0.dist-info" / "RECORD"
        record.write_bytes(CLAIM + CLAIM + b'"partial')
        (self.left / "hook.pth").touch()
        row, warnings = self.receipt()
        self.assertEqual(row["installed"]["left"], "ambiguous")
        self.assertIsNone(row["installed"]["same_release"])
        self.assertEqual(warnings, [".pth", "RECORD-incomplete"])

    def test_unsupported_hash_is_local_to_the_claim(self):
        record = self.left / "quiz-1.0.dist-info" / "RECORD"
        record.write_bytes(b"widget.py,other=hash,4\n")
        row, warnings = self.receipt()
        self.assertEqual(row["installed"]["left"], "unknown")
        self.assertIs(row["installed"]["same_release"], True)
        self.assertEqual(warnings, [])
