"""Command interruption and failed diagnostics must not leak local paths."""

from pathlib import Path
import os
import select
import signal
import socket
import subprocess
import sys
import tempfile
import unittest


CLI = Path(__file__).resolve().parents[1] / "import_swapcheck.py"


class ProcessTests(unittest.TestCase):
    def test_interrupt_during_output_discards_pending_bytes_without_traceback(self):
        with tempfile.TemporaryDirectory() as tmp:
            site = Path(tmp) / "site"
            site.mkdir()
            (site / "quiz.py").write_bytes(b"# fixture\n")
            names = ["quiz", *(f"subject_{n}" for n in range(255))]
            command = [sys.executable, "-I", "-S", "-B", CLI, "--json",
                       "--left", tmp, site, "--right", tmp, site, *names]
            # Hold a small output buffer full so SIGINT is deterministic.
            reader, writer = socket.socketpair()
            with reader, writer:
                writer.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 4096)
                with subprocess.Popen(command, stdout=writer, stderr=subprocess.PIPE) as proc:
                    try:
                        self.assertTrue(select.select([reader], [], [], 5)[0])
                        proc.send_signal(signal.SIGINT)
                        code = proc.wait(timeout=5)
                        diagnostic = proc.stderr.read()
                    finally:
                        if proc.poll() is None:
                            proc.kill()
            self.assertNotIn(b"Traceback", diagnostic)
            self.assertNotIn(os.fsencode(CLI.parent), diagnostic)
            self.assertEqual(code, 130)
            self.assertEqual(list(site.iterdir()), [site / "quiz.py"])
            self.assertEqual((site / "quiz.py").read_bytes(), b"# fixture\n")

    def test_dropped_stderr_does_not_change_missing_flag_exit_code(self):
        reader, writer = os.pipe()
        os.close(reader)
        with os.fdopen(writer, "wb") as sink:
            run = subprocess.run([sys.executable, "-I", "-S", CLI, "--help"],
                                 stderr=sink, stdout=subprocess.PIPE, timeout=5)
        self.assertEqual(run.stdout, b"")
        self.assertEqual(run.returncode, 2)

    def test_closed_stderr_never_redirects_usage_to_json_stdout(self):
        for flags in (("-I", "-S"), ("-I", "-S", "-B")):
            with self.subTest(flags=flags):
                run = subprocess.run(
                    ["/bin/sh", "-c", 'exec "$@" 2>&-', "sh", sys.executable,
                     *flags, CLI, "--json", "widget.tools"],
                    capture_output=True, timeout=5,
                )
                self.assertEqual(run.returncode, 2)
                self.assertEqual(run.stdout, b"")
