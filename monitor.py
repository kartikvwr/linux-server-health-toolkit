"""Run the Bash probes, preserve their exit status and record the evidence."""
import argparse
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

from history import LEVELS, record

ROOT = Path(__file__).resolve().parent
PREFIX = {"disk": "DISK", "memory": "MEM", "swap": "SWAP"}


def validate(config):
    if not isinstance(config, dict) or set(config) != {
        "disks", "services", "thresholds", "retention_days"
    }:
        raise ValueError("Expected disks, services, thresholds and retention_days")

    paths = config["disks"]
    if paths != "auto":
        if not isinstance(paths, list) or not paths or not all(
            isinstance(p, str) and p.startswith("/") and p.isprintable() for p in paths
        ) or len(set(paths)) != len(paths):
            raise ValueError("disks must be 'auto' or a list of distinct absolute paths")

    services = config["services"]
    if not isinstance(services, dict) or not services:
        raise ValueError("Provide at least one named HTTP service")
    for name, url in services.items():
        if not re.fullmatch(r"[A-Za-z0-9][\w.-]*", name, re.ASCII):
            raise ValueError("Use letters, digits, dots, hyphens and underscores in service names")
        if not isinstance(url, str) or not re.fullmatch(r"https?://[^\s/]+[^\s]*", url):
            raise ValueError(f"Invalid HTTP URL for {name}")

    limits = config["thresholds"]
    if not isinstance(limits, dict) or set(limits) != set(PREFIX):
        raise ValueError("Define disk, memory and swap thresholds")
    for kind, pair in limits.items():
        if not isinstance(pair, dict) or set(pair) != {"warn", "critical"} or not (
            all(type(v) is int for v in pair.values()) and 0 <= pair["warn"] <= pair["critical"] <= 100
        ):
            raise ValueError(f"Invalid {kind} thresholds. Require 0 <= warn <= critical <= 100")
    days = config["retention_days"]
    if type(days) is not int or not 1 <= days <= 3650:
        raise ValueError("retention_days must be an integer between 1 and 3650")
    return config


def local_mounts():
    # Ask GNU df for local mount targets, omitting virtual memory filesystems.
    cmd = ["df", "-l", "-x", "tmpfs", "-x", "devtmpfs", "--output=target"]
    result = subprocess.run(cmd, text=True, capture_output=True, timeout=10,
                            env={**os.environ, "LC_ALL": "C"})
    mounts = list(dict.fromkeys(result.stdout.splitlines()[1:]))
    if result.returncode or not mounts:
        raise ValueError("Cannot discover local mounts. Configure explicit disk paths.")
    return mounts


def probe(config):
    validate(config)
    paths = local_mounts() if config["disks"] == "auto" else config["disks"]
    cmd = ["bash", str(ROOT / "health.sh"), "--tsv"]
    for path in paths:
        cmd.extend(["--disk", path])
    for name, url in config["services"].items():
        cmd.extend(["--service", name, url])
    env = os.environ.copy()
    for kind, limits in config["thresholds"].items():
        env[PREFIX[kind] + "_WARN"] = str(limits["warn"])
        env[PREFIX[kind] + "_CRIT"] = str(limits["critical"])

    try:
        run = subprocess.run(cmd, env=env, text=True, capture_output=True,
                             timeout=10 + len(paths) + 4 * len(config["services"]))
    except subprocess.TimeoutExpired:
        raise ValueError("Probe exceeded its total time budget") from None
    if run.returncode not in range(3):
        raise ValueError(f"Bash probes failed to run (exit {run.returncode})")

    checks = {}
    for line in run.stdout.splitlines():
        status, kind, target, value, detail = line.split("\t")
        label = kind if target == "-" else f"{kind} {target}"
        checks[label] = {"status": status, "detail": detail,
                         "value": None if value == "-" else int(value),
                         "unit": "ms" if kind == "HTTP" else "%"}
    expected = len(paths) + 2 + len(config["services"])
    if len(checks) != expected or max(LEVELS.index(c["status"]) for c in checks.values()) != run.returncode:
        raise ValueError("Incomplete or inconsistent probe output")
    now = datetime.now(timezone.utc).isoformat(timespec="milliseconds")
    return {"timestamp": now, "status": LEVELS[run.returncode], "checks": checks}


def display(sample):
    for label, check in sample["checks"].items():
        print(f"{check['status']} {label} {check['detail']}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=ROOT / "config.json")
    parser.add_argument("--output", type=Path, default=ROOT / "output")
    args = parser.parse_args()
    try:
        config = json.loads(args.config.read_text(encoding="utf-8"))
        sample = probe(config)
        display(sample)
        report = record(sample, args.output, config["retention_days"])
        print(f"Overall {sample['status']} | Report {report}")
        return LEVELS.index(sample["status"])
    except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
        print(f"Monitor error: {exc}", file=sys.stderr)
        return 3


if __name__ == "__main__":
    sys.exit(main())
