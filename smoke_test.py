"""Exercise the real Bash command against a local, disposable web server."""
import os
import subprocess
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from threading import Thread

SCRIPT = Path(__file__).with_name("health.sh")


class HealthHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200 if self.path == "/health" else 404)
        self.end_headers()

    def log_message(self, *args):
        pass  # Keep the demo output focused on the checks.


@contextmanager
def fixture(port=0):
    # Port zero lets Linux pick a free port. The socket listens before we yield.
    with HTTPServer(("127.0.0.1", port), HealthHandler) as server:
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            yield server.server_port
        finally:
            server.shutdown()
            worker.join()
    # Leaving 'with' closes the socket before the next check.


def verify(stage, url, expected_exit, expected_http):
    run = subprocess.run(
        ["bash", SCRIPT, url], text=True, capture_output=True, timeout=6,
        env={**os.environ, "WARN_AT": "100"},  # Avoid normal host load warnings.
    )
    print(f"\n{stage} (exit {run.returncode})")
    print(run.stdout, end="")
    lines = run.stdout.splitlines()
    if (run.returncode != expected_exit or len(lines) != 4
            or not lines[0].startswith("OK disk / ")
            or not lines[1].startswith("OK memory ")
            or not lines[2].startswith("OK swap ")
            or not lines[3].startswith(expected_http)):
        raise SystemExit(f"FAIL: expected exit {expected_exit} and {expected_http}\n{run.stderr}")


def main():
    with fixture() as port:
        url = f"http://127.0.0.1:{port}/health"
        print(f"Testing {url}")
        verify("1. Healthy", url, 0, "OK HTTP app 200 in ")
    verify("2. Stopped", url, 2, "DOWN HTTP app connection failed (curl 7)")
    with fixture(port):
        verify("3. Recovered", url, 0, "OK HTTP app 200 in ")
    print("\nPASS: healthy -> stopped -> recovered")


if __name__ == "__main__":
    main()
