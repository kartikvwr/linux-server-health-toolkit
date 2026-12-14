#!/usr/bin/env bash
# Usage: WARN_AT=85 bash health.sh [http://host:port/path]
set -uo pipefail
export LC_ALL=C

url=${1-http://127.0.0.1:8000/}
warn_at=${WARN_AT-85}
if (( $# > 1 )) || [[ ! $url =~ ^https?://[^/[:space:]][^[:space:]]*$ ]] ||
   [[ ! $warn_at =~ ^([0-9]|[1-9][0-9]|100)$ ]]; then
    echo "Usage: WARN_AT=85 bash health.sh [http(s)://host/path] (threshold 0-100)" >&2
    exit 3
fi

# Keep the worst result. A successful later check must never clear an alert.
result=0
check_usage() {
    local label=$1 used=$2
    if [[ ! $used =~ ^[0-9]+$ ]]; then
        echo "DOWN $label reading unavailable"
        result=2
    elif (( used >= warn_at )); then
        echo "WARN $label $used% used"
        if (( result == 0 )); then result=1; fi
    else
        echo "OK $label $used% used"
    fi
}

disk=$(df -P / | awk 'NR == 2 { sub(/%$/, "", $5); print $5 }') || disk=""
# MemAvailable includes reclaimable cache, so it is more useful than MemFree.
memory=$(awk '
    /^MemTotal:/     { total = $2 }
    /^MemAvailable:/ { available = $2 }
    END {
        if (total > 0 && available ~ /^[0-9]+$/ && available <= total)
            print int(100 * (total - available) / total)
    }
' /proc/meminfo 2>/dev/null) || memory=""
check_usage "disk /" "$disk"
check_usage "memory" "$memory"

# A completed request can still be an error, e.g. HTTP 503.
if code=$(curl -q --silent --globoff --noproxy '*' --connect-timeout 2 \
                --max-time 3 --output /dev/null --write-out '%{http_code}' -- "$url"); then
    if [[ $code == 2?? ]]; then
        echo "OK HTTP $code"
    else
        echo "DOWN HTTP $code"
        result=2
    fi
else
    rc=$?
    case $rc in
        7)  reason="connection failed" ;;
        28) reason="timed out" ;;
        *)  reason="request failed" ;;
    esac
    echo "DOWN HTTP $reason (curl $rc)"
    result=2
fi
exit "$result"
