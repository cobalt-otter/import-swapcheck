"""Repeated roots should share a single observation within each role."""

import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


CLI = Path(__file__).resolve().parents[1] / "import_swapcheck.py"
FLAGS = ("-I", "-S", "-B")

# Count real opens in a fresh process, without replacing the filesystem or
# timing the runner. Only our named fixtures contribute to the counts.
TRACE = """
import json, runpy, sys
opens = dict.fromkeys(("local_demo.py", "site_demo.py", "RECORD"), 0)

def count(event, args):
    if event == "open" and args[0] in opens:
        opens[args[0]] += 1

sys.argv.pop(0)
sys.addaudithook(count)
try:
    runpy.run_path(sys.argv[0], run_name="__main__")
finally:
    print(json.dumps(opens), file=sys.stderr)
"""


class SharedInputTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.project = self.root / "project"
        self.site = self.root / "site"
        self.record = self.site / "sample-1.dist-info" / "RECORD"
        self.record.parent.mkdir(parents=True)
        self.project.mkdir()
        (self.project / "local_demo.py").write_bytes(b"# local\n")
        (self.site / "site_demo.py").write_bytes(b"# installed\n")

    def test_each_identical_input_is_read_just_once(self):
        self.record.write_bytes(b"site_demo.py,,\n")
        run = subprocess.run(
            [sys.executable, *FLAGS, "-c", TRACE, CLI, "--json",
             "--left", self.project, self.site, "--right", self.project, self.site,
             "local_demo", "site_demo"],
            capture_output=True, timeout=5,
        )
        self.assertEqual(run.returncode, 0, run.stderr)
        local, installed = json.loads(run.stdout)["results"]
        self.assertEqual(local["cells"]["RR"]["origin"], "project")
        self.assertEqual(installed["installed"]["right"], "no-hash")
        self.assertEqual(json.loads(run.stderr),
                         {"local_demo.py": 1, "site_demo.py": 1, "RECORD": 1})

    def test_absolute_record_spelling_is_specific_to_each_site_alias(self):
        alias = self.root / "alias"
        alias.symlink_to(self.site, target_is_directory=True)
        self.record.write_text(f"{alias}/site_demo.py,,\n", encoding="utf-8")
        run = subprocess.run(
            [sys.executable, *FLAGS, CLI, "--json",
             "--left", self.project, self.site, "--right", self.project, alias, "site_demo"],
            capture_output=True, timeout=5,
        )
        self.assertEqual(run.returncode, 0, run.stderr)
        installed = json.loads(run.stdout)["results"][0]["installed"]
        self.assertEqual((installed["left"], installed["right"]), ("unclaimed", "no-hash"))
