# Reference solution for cpu-load.
set -euo pipefail
A=/root/answers.txt

# 1. Load against the budget
awk '{print $1, $2, $3}' /proc/loadavg > /root/load.txt
read -r quota period < /sys/fs/cgroup/cpu.max

# 2. vmstat
vmstat 1 5 > /root/vmstat.txt

# 3. Load of our own, caught by top, then stopped
yes > /dev/null &
ypid=$!
sleep 1
top -b -n 1 > /root/top.txt
kill "$ypid"; wait "$ypid" 2>/dev/null || true

# 4. Per CPU
mpstat -P ALL 1 1 > /root/mpstat.txt

# 5. The miner: find a live instance and trace it to the loop that restarts it.
# Each instance lives only 0.5s, so it (and its timeout parent) can exit between two of these
# commands; under set -e that used to end the script silently. Retry the whole trace instead.
trace_miner() {
  pid=$(pgrep -x kdevtmpfsi | head -n1) && [ -n "$pid" ] || return 1
  path=$(readlink "/proc/$pid/exe") && [ -n "$path" ] || return 1
  # Walk up the PPIDs past helpers like timeout until we reach the shell loop.
  ppid=$pid
  while :; do
    ppid=$(ps -o ppid= -p "$ppid" | tr -d ' ') && [ -n "$ppid" ] || return 1
    [ "$ppid" -gt 1 ] || return 1
    case "$(ps -o args= -p "$ppid")" in "/bin/sh "*) break ;; esac
  done
  parent=$(ps -o args= -p "$ppid" | awk '{print $NF}') && [ -n "$parent" ]
}
for _ in $(seq 1 50); do trace_miner && break; sleep 0.1; done
[ -n "${parent:-}" ] || { echo "solve.sh: could not trace the miner to its parent loop" >&2; exit 1; }
is=$(for f in /usr/bin/*; do [ -f "$f" ] && cmp -s "$f" "$path" && basename "$f" && break; done)
kill "$ppid"
sleep 1
pkill -x kdevtmpfsi || true
rm -f "$path" "$parent"

{
  echo "VISIBLE_CPUS=$(nproc)"
  echo "CPU_LIMIT=$(( quota / period ))"
  echo "VMSTAT_RUNQ_COLUMN=r"
  echo "VMSTAT_STEAL_COLUMN=st"
  echo "MINER_NAME=kdevtmpfsi"
  echo "MINER_PATH=$path"
  echo "MINER_IS=$is"
  echo "MINER_PARENT=$parent"
} > "$A"
