# Linux Server Health Toolkit

[![Linux health checks](https://github.com/kartikvwr/linux-server-health-toolkit/actions/workflows/ci.yml/badge.svg)](https://github.com/kartikvwr/linux-server-health-toolkit/actions/workflows/ci.yml) · [Sample incident report](examples/sample-report.md) · [Configuration](config.json)

A support engineer gets a service outage ticket. By the time they investigate, the endpoint is responding again. **When did the failure occur, and what did the client see?** This toolkit records the readings and status changes needed to answer both questions.

Bash checks Linux disk usage, RAM, swap and HTTP services. Python records a JSON object per run, generates a daily Markdown report and compresses older logs. Everything runs locally with the Python standard library.

## Reproduce an outage on a Mac or Linux laptop

Start Docker Desktop. If you already have the project, open its directory and skip the first two commands.

```bash
git clone https://github.com/kartikvwr/linux-server-health-toolkit.git
cd linux-server-health-toolkit
docker build -t gso-health .
docker run --rm --network none gso-health
```

The first build downloads an Ubuntu 24.04 image with Python and curl. Repeat the last command for an offline demo. No published ports, systemd or elevated container privileges are needed.

| Stage | What happens on the same loopback port | Probe exit |
| --- | --- | --- |
| Healthy | Python serves `/health` and curl gets HTTP 200 | 0 |
| Stopped | The listener closes and curl returns error 7 | 2 |
| Recovered | Python starts a new listener and curl gets HTTP 200 | 0 |

The demo prints the report and `PASS: healthy -> stopped -> recovered`. The middle failure is intentional. The test itself succeeds only when each check matches expectations. It sets resource thresholds to 100% to isolate the HTTP behavior and expects usage below 100%.

To keep the JSONL and Markdown files on your laptop, run this from the project directory. Every run gets a new subfolder.

```bash
mkdir -p demo-output
docker run --rm --network none --user "$(id -u):$(id -g)" \
  -v "$PWD/demo-output:/demo" gso-health python3 smoke_test.py --output /demo
```

## Check a Linux machine

Run these commands on Linux with Bash, GNU coreutils, awk, curl and Python 3.10 or later. In Docker, `/` is the container filesystem, `127.0.0.1` is the container itself and memory readings describe the Linux VM. They do not measure macOS or a container's cgroup limit.

```bash
# Quick check. Change the URL to a service you run.
bash health.sh http://127.0.0.1:8000/
echo $?

# Check each configured path and both services in one pass.
bash health.sh --disk / --disk /var \
  --service web http://127.0.0.1:8000/ \
  --service api http://127.0.0.1:9000/health

# For repeatable monitoring, edit your copy before running the next command.
cp -n config.json config.local.json
python3 monitor.py --config config.local.json --output output
```

The Bash command prints a snapshot. The Python runner calls the same probes and saves the results, even for a failed service. Service names appear in the logs. URLs, headers and response bodies stay out of the records.

| Check | Default WARN / DOWN | How to interpret it |
| --- | --- | --- |
| Disk | 80% / 95% | `df -Pk` reports the filesystem containing each path. Use `"disks": "auto"` for local mounts excluding tmpfs and devtmpfs. |
| Memory | 85% / 95% | Percentage used is `100 × (MemTotal − MemAvailable) / MemTotal`, rounded down. Available RAM includes reclaimable cache. |
| Swap | 50% / 95% | Percentage used comes from `SwapTotal` and `SwapFree`. A machine with no swap reports `OK swap disabled`. |
| HTTP | Only 2xx is OK | Direct GET with 2 seconds to connect and 3 seconds total per service. Reports status and elapsed milliseconds. Redirects are reported as received. |

Edit `thresholds` for individual resources and `services` for named URLs. Set `disks` to an array of absolute paths or the string `"auto"`. A warning threshold must be less than or equal to its critical threshold. Checks run sequentially.

**Exit codes** are 0 for OK, 1 for WARN, 2 for DOWN and 3 for invalid configuration or a runner error. The most severe reading wins. A missing resource reading also returns DOWN. A successful last probe cannot clear an earlier failure in the same run.

## Troubleshoot a ticket

Open an isolated Linux shell with `docker run --rm -it --network none gso-health bash`. Inside it, run the following commands.

```bash
python3 -m http.server 8000 --bind 127.0.0.1 >/tmp/http.log 2>&1 &
server=$!
sleep 1
python3 monitor.py
bash health.sh http://127.0.0.1:8000/missing
tail -n 2 /tmp/http.log
WARN_AT=0 bash health.sh
kill "$server"
wait "$server" 2>/dev/null
python3 monitor.py
cat output/report-*.md
exit
```

- **HTTP 404** means the server answered. Check the request path against the access log.
- **Curl 7** means the connection failed. Check the address, port and listener. This alone cannot establish why a process stopped.
- **Curl 28** means the time budget expired. Check service latency and network reachability.
- **WARN** can be demonstrated with `WARN_AT=0` without filling a disk or consuming RAM.

The manual exercise leaves the service down so you can inspect the failure. The automated demo additionally restarts it and verifies recovery.

## History and scheduling

Each `monitor.py` invocation writes to a dedicated output directory. Use a separate directory for each host. The runner serializes file updates with a lock.

| File | Purpose |
| --- | --- |
| `health-YYYY-MM-DD.jsonl` | One timestamped snapshot per line, with a status, numeric value, unit and detail for each check |
| `report-YYYY-MM-DD.md` | Latest readings, worst state and observed changes that UTC day |
| `health-YYYY-MM-DD.jsonl.gz` | Prior days compressed on the next run |

`retention_days` defaults to 7, including today. Rotation expires only the toolkit's dated logs and reports in that directory. Use [the cron example](examples/crontab.txt) for a five-minute Linux schedule. Scheduling is optional and nothing edits your crontab automatically.

## Code and tests

| File | What to read |
| --- | --- |
| [health.sh](health.sh) | Resource calculations, timeout handling and exit codes |
| [monitor.py](monitor.py) | Config validation and conversion from tab-separated probe output to structured readings |
| [history.py](history.py) | Status changes, daily reports, compression and retention |
| [smoke_test.py](smoke_test.py) | Loopback server, stop/restart sequence and report assertions |

On Ubuntu run `bash -n health.sh`, `python3 -B -m unittest discover -s tests -v` and `python3 smoke_test.py`. [GitHub Actions](.github/workflows/ci.yml) also builds the Docker image, runs it offline and checks the monitor's exit code. The run summary includes the incident report. CI runs on pushes and pull requests with read-only repository access. There is no deployment step.

## Reference

Inspired by [Jahnavi A Reddy’s Linux Server Health Toolkit](https://github.com/jjahnaviareddy/linux-server-health-toolkit) (MIT). This independent implementation uses HTTP probes so it can run in a standard Ubuntu container.
