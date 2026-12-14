"""Exercise real Bash parsing, daily reporting and rotation without a network."""
import gzip
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from history import record, render, rotate
from monitor import ROOT, local_mounts, probe, validate


def reading(day, minute, status, detail):
    return {
        "timestamp": f"2026-05-{day:02d}T09:{minute:02d}:00.000+00:00",
        "status": status,
        "checks": {"HTTP app": {"status": status, "detail": detail}},
    }


class MonitorTests(unittest.TestCase):
    def setUp(self):
        self.config = json.loads((ROOT / "config.json").read_text())
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)

    def test_invalid_config(self):
        for key, value in [
            ("retention_days", 0), ("retention_days", True), ("disks", ["/", "/"]),
            ("disks", "relative"), ("services", {}), ("services", {"x": "file:///etc"}),
            ("thresholds", {}), ("unknown", 123)
        ]:
            with self.subTest(key=key), self.assertRaises(ValueError):
                validate({**self.config, key: value})
        self.config["thresholds"]["swap"]["warn"] = 99
        with self.assertRaises(ValueError):
            validate(self.config)

    def test_automatic_mount_discovery_preserves_spaces(self):
        response = subprocess.CompletedProcess([], 0, stdout="Mounted on\n/\n/data disk\n/\n")
        with patch("monitor.subprocess.run", return_value=response):
            self.assertEqual(local_mounts(), ["/", "/data disk"])

    def test_probe_to_json_and_markdown(self):
        # Keep df, awk and the Bash script real. Substitute just the service and procfs data.
        mem = self.folder / "meminfo"
        mem.write_text("MemTotal: 1000\nMemAvailable: 200\nSwapTotal: 0\nSwapFree: 0\n")
        curl = self.folder / "curl"
        curl.write_text("#!/bin/sh\necho '503 0.021'\n")
        curl.chmod(0o700)
        self.config["services"] = {"orders": "http://local/orders?private=hidden"}
        self.config["thresholds"]["memory"]["warn"] = 75
        env = {"PATH": f"{self.folder}:{os.environ['PATH']}", "MEMINFO_FILE": str(mem)}
        with patch.dict(os.environ, env):
            sample = probe(self.config)
        self.assertEqual(sample["status"], "DOWN")
        self.assertEqual(sample["checks"]["memory"]["status"], "WARN")
        self.assertEqual(sample["checks"]["HTTP orders"]["value"], 21)
        md = record(sample, self.folder, 7)
        self.assertIn("503 in 21 ms", md.read_text())
        raw = next(self.folder.glob("*.jsonl")).read_text()
        self.assertNotIn("hidden", raw + md.read_text())
        self.assertEqual(json.loads(raw), sample)

    def test_recovery_keeps_evidence(self):
        samples = [reading(1, 0, "OK", "200"), reading(1, 5, "DOWN", "503"),
                   reading(1, 10, "DOWN", "503"), reading(1, 15, "OK", "200")]
        for item in samples:
            report = record(item, self.folder, 7)
        text = report.read_text()
        self.assertIn("**Latest** OK", text)
        self.assertIn("**Worst** DOWN", text)
        self.assertEqual(text.count("OK → DOWN"), 1)
        self.assertEqual(text.count("DOWN → OK"), 1)
        self.assertEqual(len(next(self.folder.glob("*.jsonl")).read_text().splitlines()), 4)

    def test_age_based_rotation_and_expiry(self):
        old = reading(1, 0, "OK", "200")
        md = record(old, self.folder, 2)
        record(reading(2, 0, "WARN", "slow"), self.folder, 2)
        archive = self.folder / "health-2026-05-01.jsonl.gz"
        with gzip.open(archive, "rt") as source:
            self.assertEqual(json.load(source), old)
        self.assertFalse((self.folder / "health-2026-05-01.jsonl").exists())
        record(reading(3, 0, "OK", "200"), self.folder, 2)
        self.assertFalse(archive.exists())
        self.assertFalse(md.exists())
        self.assertTrue((self.folder / "health-2026-05-02.jsonl.gz").exists())

    def test_rotation_leaves_unrelated_files_and_links_alone(self):
        from datetime import date
        names = ["notes.md", "health-2000-01-01.md", "report-2000-01-01.jsonl",
                 "health-2024-99-99.jsonl", "health-2050-01-01.jsonl"]
        for name in names:
            (self.folder / name).write_text("keep")
        link = self.folder / "health-2000-01-01.jsonl"
        link.symlink_to(self.folder / "notes.md")
        rotate(self.folder, date(2026, 5, 4), 2)
        self.assertTrue(link.is_symlink())
        for name in names:
            self.assertEqual((self.folder / name).read_text(), "keep")

    def test_failure_to_archive_keeps_original(self):
        record(reading(1, 0, "OK", "200"), self.folder, 7)
        with patch("history.shutil.copyfileobj", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                record(reading(2, 0, "OK", "200"), self.folder, 7)
        self.assertTrue((self.folder / "health-2026-05-01.jsonl").exists())
        self.assertFalse((self.folder / "health-2026-05-01.jsonl.gz").exists())

    def test_first_bad_reading_and_markdown_escape(self):
        text = render([reading(1, 0, "DOWN", "a|b")])
        self.assertIn("First reading → DOWN", text)
        self.assertIn(r"a\|b", text)
