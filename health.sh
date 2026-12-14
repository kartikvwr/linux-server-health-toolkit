#!/usr/bin/env bash
# Linux probes. Human output by default, or five tab-separated fields for monitor.py.
set -uo pipefail
export LC_ALL=C

usage() {
    echo "Usage: bash health.sh [--tsv] [--disk PATH]... [--service NAME URL]... [URL]" >&2
    exit 3
}

tsv=0
paths=()
names=()
urls=()
while (( $# )); do
    case $1 in
        --tsv) tsv=1; shift ;;
        --disk) (( $# >= 2 )) || usage; paths+=("$2"); shift 2 ;;
        --service) (( $# >= 3 )) || usage; names+=("$2"); urls+=("$3"); shift 3 ;;
        http://*|https://*) names+=("app"); urls+=("$1"); shift ;;
        *) usage ;;
    esac
done
(( ${#paths[@]} )) || paths=(/)
if (( ${#urls[@]} == 0 )); then
    names=(app)
    urls=(http://127.0.0.1:8000/)
fi
for path in "${paths[@]}"; do
    [[ $path == /* && ! $path =~ [[:cntrl:]] ]] || usage
done
for i in "${!urls[@]}"; do
    [[ ${names[i]} =~ ^[A-Za-z0-9_.-]+$ ]] || usage
    [[ ${urls[i]} =~ ^https?://[^/[:space:]][^[:space:]]*$ ]] || usage
done

# WARN_AT keeps the original one-command threshold override for demos.
disk_warn=${DISK_WARN-${WARN_AT-80}}
mem_warn=${MEM_WARN-${WARN_AT-85}}
swap_warn=${SWAP_WARN-${WARN_AT-50}}
default_crit=95
if [[ -n ${WARN_AT+x} ]]; then default_crit=100; fi
disk_crit=${DISK_CRIT-$default_crit}
mem_crit=${MEM_CRIT-$default_crit}
swap_crit=${SWAP_CRIT-$default_crit}

validate_pair() {
    local pct='^([0-9]|[1-9][0-9]|100)$'
    if [[ ! $1 =~ $pct || ! $2 =~ $pct ]] || (( $1 > $2 )); then
        echo "Expected integer thresholds with 0 <= WARN <= CRIT <= 100" >&2
        exit 3
    fi
}
validate_pair "$disk_warn" "$disk_crit"
validate_pair "$mem_warn" "$mem_crit"
validate_pair "$swap_warn" "$swap_crit"

result=0
emit() {
    local level=$1 kind=$2 target=$3 value=$4 detail=$5
    case $level in
        DOWN) result=2 ;;
        WARN) if (( result == 0 )); then result=1; fi ;;
    esac
    if (( tsv )); then
        printf '%s\t%s\t%s\t%s\t%s\n' "$level" "$kind" "$target" "$value" "$detail"
    else
        [[ $target == "-" ]] && target="" || target=" $target"
        echo "$level $kind$target $detail"
    fi
}

resource() {
    local kind=$1 target=$2 used=$3 warn=$4 crit=$5 level=OK
    if [[ ! $used =~ ^[0-9]+$ ]]; then
        emit DOWN "$kind" "$target" - "reading unavailable"
        return
    fi
    if (( used >= crit )); then level=DOWN
    elif (( used >= warn )); then level=WARN
    fi
    emit "$level" "$kind" "$target" "$used" "$used% used"
}

for path in "${paths[@]}"; do
    used=$(df -Pk -- "$path" 2>/dev/null | awk 'NR == 2 { sub(/%$/, "", $5); print $5 }') || used=""
    resource disk "$path" "$used" "$disk_warn" "$disk_crit"
done

# MemAvailable includes reclaimable cache. Zero swap capacity is valid.
read -r ram swap < <(awk '
    function used(total, free) {
        if (total !~ /^[0-9]+$/ || free !~ /^[0-9]+$/ || free > total) return "-"
        return total > 0 ? int(100 * (total - free) / total) : "-"
    }
    /^MemTotal:/     { mt=$2 }
    /^MemAvailable:/ { ma=$2 }
    /^SwapTotal:/    { st=$2 }
    /^SwapFree:/     { sf=$2 }
    END { print used(mt,ma), (st == "0" ? "off" : used(st,sf)) }
' "${MEMINFO_FILE:-/proc/meminfo}" 2>/dev/null) || { ram=-; swap=-; }
resource memory - "$ram" "$mem_warn" "$mem_crit"
if [[ $swap == off ]]; then
    emit OK swap - - "disabled"
else
    resource swap - "$swap" "$swap_warn" "$swap_crit"
fi

# Record a service label, never the URL or response body.
for i in "${!urls[@]}"; do
    name=${names[i]}
    if reply=$(curl -q --silent --globoff --noproxy '*' --connect-timeout 2 --max-time 3 \
                    --output /dev/null --write-out '%{http_code} %{time_total}' -- "${urls[i]}"); then
        read -r code seconds <<< "$reply"
        ms=$(awk -v seconds="$seconds" 'BEGIN { printf "%.0f", seconds * 1000 }')
        if [[ $code == 2[0-9][0-9] ]]; then level=OK; else level=DOWN; fi
        emit "$level" HTTP "$name" "$ms" "$code in $ms ms"
    else
        rc=$?
        case $rc in
            6)  reason="DNS lookup failed" ;;
            7)  reason="connection failed" ;;
            28) reason="timed out" ;;
            *)  reason="request failed" ;;
        esac
        emit DOWN HTTP "$name" - "$reason (curl $rc)"
    fi
done
exit "$result"
