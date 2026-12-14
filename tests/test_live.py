"""Live CLI checks on the Ubuntu runner. All HTTP traffic stays on loopback."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from monitor import ROOT, local_mounts
from smoke_test import fixture


@unittest.skipUnless(sys.platform.startswith("linux"), "requires Linux procfs and GNU df")
class LiveTests(unittest.TestCase):
    def test_mount_discovery_finds_root(self):
        self.assertIn("/", local_mounts())

    def test_wrong_route_then_resource_warning(self):
        with tempfile.TemporaryDirectory() as tmp, fixture() as port:
            folder = Path(tmp)
            config = json.loads((ROOT / "config.json").read_text())
            config["thresholds"]["memory"]["warn"] = 0
            config["thresholds"]["memory"]["critical"] = 100
            config["thresholds"]["swap"]["critical"] = 100
            config["thresholds"]["disk"]["critical"] = 100
            settings = folder / "local.json"
            for route, code in [("/missing", 2), ("/health", 1)]:
                config["services"]["app"] = f"http://127.0.0.1:{port}{route}"
                settings.write_text(json.dumps(config))
                run = subprocess.run([sys.executable, ROOT / "monitor.py", "--config", settings,
                                      "--output", folder], text=True, capture_output=True, timeout=10)
                self.assertEqual(run.returncode, code, run.stdout + run.stderr)
                self.assertIn("WARN memory", run.stdout)
                self.assertIn("DOWN HTTP app 404" if code == 2 else "OK HTTP app 200", run.stdout)
            self.assertTrue(list(folder.glob("report-*.md")))
