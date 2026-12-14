# Linux Server Health Toolkit

Use `health.sh` to answer three support questions. Is the root filesystem filling up? Is Linux low on available memory? Can a client reach the HTTP endpoint and get a successful response?

## Run the demo on an M2 Mac

Start Docker Desktop. Open Terminal in the project folder containing `Dockerfile`. If you downloaded a ZIP, extract it first and open the extracted folder.

```bash
docker build -t gso-health .
docker run --rm --network none gso-health
```

The first build downloads the Ubuntu 24.04 image `buildpack-deps:noble-scm` from Docker Hub. It includes the tools for the demo, so the build skips Ubuntu package mirrors. Docker checks Bash syntax and runs the smoke test offline during the first build. Run the last command again anytime for a fresh offline demo. The container uses an unprivileged user and loopback only. No published ports or systemd are needed.

The smoke test starts a Python HTTP server on a free loopback port, stops it, then restarts it on the **same port**. Expect this sequence with your own port and percentages.

```text
Testing http://127.0.0.1:32211/health

1. Healthy (exit 0)
OK disk / 43% used
OK memory 35% used
OK HTTP 200

2. Stopped (exit 2)
OK disk / 43% used
OK memory 35% used
DOWN HTTP connection failed (curl 7)

3. Recovered (exit 0)
OK disk / 43% used
OK memory 35% used
OK HTTP 200

PASS: healthy -> stopped -> recovered
```

The middle failure is intentional. The test itself exits 0 only if all three stages match. It sets `WARN_AT=100` to avoid ordinary load warnings and expects both readings below 100%.

On Ubuntu with Bash, curl, awk, df and Python 3 installed, run the same checks directly.

```bash
bash -n health.sh
python3 smoke_test.py
```

## Read the result

Run `bash health.sh [URL]` inside Linux. The default is `http://127.0.0.1:8000/`. Use `echo $?` immediately afterward to see the exit code.

| Exit | Meaning |
| --- | --- |
| 0 | OK. Both readings are below the threshold and HTTP returned 2xx. |
| 1 | WARN. Disk or memory usage reached the threshold, 85% by default. |
| 2 | DOWN. HTTP failed, returned a non-2xx response, or a resource reading was unavailable. This overrides WARN. |
| 3 | Usage error. Check the URL format, argument count and integer threshold (0–100). |

- **Disk** uses the percentage reported by `df -P /` for the root filesystem.
- **Memory** uses `100 × (MemTotal − MemAvailable) / MemTotal` from `/proc/meminfo`, rounded down. Available memory includes reclaimable cache. In Docker Desktop this reflects the Linux VM. Use separate metrics for macOS or a container's RAM limit.
- **HTTP** uses one direct curl GET with a 2-second connection limit and a 3-second total limit. Redirects are reported as received.

## Troubleshoot a bad path versus a stopped service

Open a shell in a fresh container from your Mac.

```bash
docker run --rm -it --network none gso-health bash
```

Run the following inside the container. This manual server serves the current directory, so its working path is `/`.

```bash
python3 -m http.server 8000 --bind 127.0.0.1 >/tmp/http.log 2>&1 &
server=$!
sleep 1

bash health.sh http://127.0.0.1:8000/missing
echo $?                 # 2. HTTP 404 means a server answered.
tail -n 2 /tmp/http.log # Check the requested path.
bash health.sh          # Correct the path to / and expect HTTP 200.
WARN_AT=0 bash health.sh
echo $?                 # 1. Force WARN without filling the disk.

kill "$server"
wait "$server" 2>/dev/null
bash health.sh
echo $?                 # 2. Curl 7 means the connection failed.
exit
```

A 404 points you toward the route. For curl 7, check the address, port and listener before assuming the process crashed. The automated test verifies recovery by restarting the fixture and probing the original URL again.

## CI and reference

On pushes and pull requests, `.github/workflows/ci.yml` runs `bash -n health.sh` and `python3 smoke_test.py` on Ubuntu. It has read-only repository access and no deployment step.

Inspired by [Jahnavi A Reddy’s Linux Server Health Toolkit](https://github.com/jjahnaviareddy/linux-server-health-toolkit) (MIT). This implementation was written independently and uses HTTP for the service check.
