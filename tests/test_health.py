"""Deterministic boundary tests. The smoke test separately uses real curl and Linux."""
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class ProbeTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.mem = self.folder / "meminfo"
        self.memory(available=700, swap=0, free=0)
        self.stub("df", """[ "$3" != "/missing" ] || exit 1
echo 'Filesystem 1024-blocks Used Available Capacity Mounted on'
echo "/dev/example 1000 450 550 $DISK% $3"
""")
        self.stub("curl", """case "$*" in
    */slow) exit 28 ;;
    */absent) exit 7 ;;
    */dns) exit 6 ;;
    */bad) echo '503 0.038' ;;
    */moved) echo '302 0.045' ;;
    *) echo '204 0.012' ;;
esac
""")

    def stub(self, name, body):
        path = self.folder / name
        path.write_text("#!/bin/sh\n" + body)
        path.chmod(0o700)

    def memory(self, available, swap, free):
        self.mem.write_text(
            f"MemTotal: 1000 kB\nMemAvailable: {available} kB\n"
            f"SwapTotal: {swap} kB\nSwapFree: {free} kB\n"
        )

    def probe(self, expected, *args, **overrides):
        env = {"PATH": f"{self.folder}:{os.environ['PATH']}",
               "MEMINFO_FILE": str(self.mem), "DISK": "45", **overrides}
        run = subprocess.run(["bash", ROOT / "health.sh", *args], env=env,
                             text=True, capture_output=True, timeout=8)
        self.assertEqual(run.returncode, expected, run.stdout + run.stderr)
        return run.stdout

    def test_percentages_and_disabled_swap(self):
        lines = self.probe(0).splitlines()
        self.assertEqual(lines, ["OK disk / 45% used", "OK memory 30% used",
                                 "OK swap disabled", "OK HTTP app 204 in 12 ms"])

    def test_disk_boundaries(self):
        for used, code in [(79, 0), (80, 1), (94, 1), (95, 2), (100, 2)]:
            with self.subTest(used=used):
                self.probe(code, DISK=str(used))

    def test_global_warning_override(self):
        self.assertIn("WARN memory", self.probe(1, WARN_AT="0"))

    def test_memory_and_swap_boundaries(self):
        self.memory(150, 1000, 500)
        out = self.probe(1)
        self.assertIn("WARN memory 85%", out)
        self.assertIn("WARN swap 50%", out)
        self.memory(50, 1000, 50)
        out = self.probe(2)
        self.assertIn("DOWN memory 95%", out)
        self.assertIn("DOWN swap 95%", out)

    def test_bad_reading_cannot_be_masked(self):
        self.mem.write_text("MemTotal: 123 kB\n")
        self.assertIn("DOWN memory reading unavailable", self.probe(2, DISK="85"))

    def test_paths_are_independent(self):
        out = self.probe(2, "--disk", "/missing", "--disk", "/data drive")
        self.assertIn("DOWN disk /missing", out)
        self.assertIn("OK disk /data drive", out)

    def test_multiple_services_preserve_failure(self):
        out = self.probe(2, "--service", "api", "http://local/bad",
                        "--service", "web", "http://local/ok", DISK="88")
        self.assertIn("DOWN HTTP api 503 in 38 ms", out)
        self.assertIn("OK HTTP web 204 in 12 ms", out)

    def test_transport_errors_and_redirects(self):
        for route, detail in [("slow", "timed out"), ("dns", "DNS lookup failed"),
                              ("absent", "connection failed"), ("moved", "302 in")]:
            with self.subTest(route=route):
                self.assertIn(detail, self.probe(2, "http://local/" + route))

    def test_machine_output_excludes_url(self):
        out = self.probe(0, "--tsv", "--service", "web", "https://local/?private=hidden")
        self.assertNotIn("hidden", out)
        self.assertIn("OK\tHTTP\tweb\t12\t204 in 12 ms", out)

    def test_invalid_settings(self):
        for args in [("file:///etc",), ("--disk", "relative"), ("--service", "web"),
                     ("--service", "bad name", "http://local"), ("--disk", "/a\tb")]:
            self.probe(3, *args)
        self.probe(3, MEM_WARN="90", MEM_CRIT="80")
        self.probe(3, WARN_AT="999")
        self.probe(3, SWAP_WARN="03")
