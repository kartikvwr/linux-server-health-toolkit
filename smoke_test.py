"""Prove that the service check detects a real local outage and its recovery."""
import argparse
import json
import tempfile
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from threading import Thread

from history import LEVELS, record
from monitor import display, probe


class HealthHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200 if self.path == "/health" else 404)
        self.end_headers()

    def log_message(self, *args):
        pass


@contextmanager
def fixture(port=0):
    # Bind before probing. Port zero lets Linux choose an available port.
    with HTTPServer(("127.0.0.1", port), HealthHandler) as server:
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            yield server.server_port
        finally:
            server.shutdown()
            worker.join()


def verify(stage, url, expected_exit, expected_detail, folder):
    # Never use a personal configuration or an external service in a test.
    config = {
        "disks": ["/"], "services": {"app": url}, "retention_days": 7,
        "thresholds": {k: {"warn": 100, "critical": 100} for k in ("disk", "memory", "swap")},
    }
    sample = probe(config)
    exit_code = LEVELS.index(sample["status"])
    print(f"\n{stage} (exit {exit_code})")
    display(sample)
    service = sample["checks"]["HTTP app"]
    if (exit_code != expected_exit or service["status"] != LEVELS[expected_exit]
            or not service["detail"].startswith(expected_detail)
            or any(row["status"] != "OK" for key, row in sample["checks"].items() if key != "HTTP app")):
        raise SystemExit(f"FAIL: expected exit {expected_exit} and {expected_detail}")
    return record(sample, folder, config["retention_days"])


def demo(folder):
    with fixture() as port:
        url = f"http://127.0.0.1:{port}/health"
        print(f"Testing {url}")
        verify("1. Healthy", url, 0, "200 in ", folder)
    verify("2. Stopped", url, 2, "connection failed (curl 7)", folder)
    with fixture(port):
        report = verify("3. Recovered", url, 0, "200 in ", folder)

    summary = report.read_text(encoding="utf-8")
    # UTC midnight can split this run across two daily reports.
    if len(list(folder.glob("report-*.md"))) == 1:
        if "OK → DOWN" not in summary or "DOWN → OK" not in summary:
            raise SystemExit("FAIL: report missed a status change")
        log = next(folder.glob("health-*.jsonl"))
        statuses = [json.loads(line)["status"] for line in log.read_text().splitlines()]
        if statuses != ["OK", "DOWN", "OK"]:
            raise SystemExit("FAIL: unexpected history")
    print("\n" + summary)
    print("PASS: healthy -> stopped -> recovered")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, help="Keep reports in a fresh demo subdirectory")
    args = parser.parse_args()
    if args.output:
        args.output.mkdir(parents=True, exist_ok=True)
        folder = Path(tempfile.mkdtemp(prefix="demo-", dir=args.output))
        demo(folder)
        print(f"Saved demo files in {folder}")
    else:
        with tempfile.TemporaryDirectory() as tmp:
            demo(Path(tmp))
