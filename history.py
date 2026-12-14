"""UTC history, daily incident summaries and bounded retention for this toolkit."""
import fcntl
import gzip
import json
import os
import re
import shutil
import tempfile
from contextlib import contextmanager
from datetime import date
from pathlib import Path

LEVELS = ("OK", "WARN", "DOWN")
OWNED = re.compile(r"(health|report)-(\d{4}-\d{2}-\d{2})(\.jsonl(?:\.gz)?|\.md)")


def cell(text):
    return text.replace("|", r"\|").replace("<", "&lt;").replace("\n", " ")


def render(samples):
    latest = samples[-1]
    day = latest["timestamp"][:10]
    peak = max((s["status"] for s in samples), key=LEVELS.index)
    lines = [
        f"# Linux health report · {day} UTC", "",
        f"**Latest** {latest['status']} &nbsp; · &nbsp; **Worst** {peak} "
        f"&nbsp; · &nbsp; **Samples** {len(samples)}", "",
        f"## Latest readings at {latest['timestamp'][11:23]} UTC", "",
        "| Check | Status | Reading |", "| --- | --- | --- |",
    ]
    for name, check in latest["checks"].items():
        lines.append(f"| {cell(name)} | {check['status']} | {cell(check['detail'])} |")

    changes = []
    last = {}
    for sample in samples:
        for name, check in sample["checks"].items():
            before = last.get(name)
            after = check["status"]
            if before != after and (before or after != "OK"):
                changes.append(f"| {sample['timestamp'][11:23]} | {cell(name)} | "
                               f"{before or 'First reading'} → {after} | {cell(check['detail'])} |")
            last[name] = after
    lines.extend(["", "## Status changes", ""])
    if changes:
        lines.extend(["| Time (UTC) | Check | Change | Evidence |", "| --- | --- | --- | --- |", *changes])
    else:
        lines.append("No alerts observed in this sample window.")
    lines.extend(["", "Times show when each state was observed. An outage can start or end between checks.", ""])
    return "\n".join(lines)


@contextmanager
def atomic_file(path):
    """Keep the last complete report or archive visible until its replacement is ready."""
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        temp = Path(tmp.name)
    try:
        yield temp
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def rotate(folder, today, keep):
    """Compress completed days. Expire only our dated logs and reports."""
    for path in folder.iterdir():
        match = OWNED.fullmatch(path.name)
        if not match or path.is_symlink() or not path.is_file():
            continue
        kind, stamp, suffix = match.groups()
        if (kind == "report") != (suffix == ".md"):
            continue
        try:
            age = (today - date.fromisoformat(stamp)).days
        except ValueError:
            continue
        if age >= keep:
            path.unlink()
        elif age > 0 and suffix == ".jsonl":
            archive = path.with_suffix(".jsonl.gz")
            with atomic_file(archive) as temp:
                with path.open("rb") as src, gzip.open(temp, "wb") as dest:
                    shutil.copyfileobj(src, dest)
            path.unlink()


def record(sample, folder, keep):
    folder.mkdir(parents=True, exist_ok=True)
    day = date.fromisoformat(sample["timestamp"][:10])
    log = folder / f"health-{day}.jsonl"
    report = folder / f"report-{day}.md"
    # Overlapping cron runs must not interleave writes or race during rotation.
    with (folder / ".health.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if log.is_symlink():
            raise ValueError("Refusing to append to a symbolic link")
        with log.open("a", encoding="utf-8") as out:
            out.write(json.dumps(sample, separators=(",", ":")) + "\n")
        with log.open(encoding="utf-8") as source:
            rows = [json.loads(line) for line in source if line.strip()]
        rows.sort(key=lambda row: row["timestamp"])
        with atomic_file(report) as temp:
            temp.write_text(render(rows), encoding="utf-8")
        rotate(folder, day, keep)
    return report
