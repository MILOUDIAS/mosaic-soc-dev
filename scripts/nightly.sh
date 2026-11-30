#!/bin/bash
# Copyright 2026 MOSAIC-SoC contributors
# SPDX-License-Identifier: Apache-2.0 WITH SHL-2.1
#
# The regression sweep (scripts/run_sweep.sh) once a night, out of the way of
# whoever uses the machine:
#
#   scripts/nightly.sh install           # a systemd user timer, nightly at 02:30
#   scripts/nightly.sh status            # the timer, a run in progress, the last nights
#   scripts/nightly.sh run [--only RE]   # one guarded sweep now, in its own unit
#   scripts/nightly.sh units             # print the unit files install writes
#   scripts/nightly.sh uninstall         # the timer; build/nightly/ stays
#
# The guards; the night's REPORT says which one acted and why:
#   - it does not start while a sweep, a simulator, a synthesis or a physical
#     flow runs, or with under 8 GiB of memory and swap or 20 GiB of disk free;
#   - it stops, keeping the steps it ran, when a physical flow (OpenROAD,
#     KLayout, Magic, Netgen) or another sweep starts, when memory and swap
#     fall under 2 GiB, or after 6 hours;
#   - it runs at nice 19 with idle I/O, and first for the OOM killer
#     (OOMScoreAdjust=1000): a shortage ends the sweep, not your run;
#   - PDK_ROOT and PDK are unset, so no step reaches a PDK outside the
#     repository (AGENTS.md rule 10); the opt-in steps, which harden for
#     hours, never run;
#   - it writes under build/nightly/ only, keeps 14 nights, and reports the
#     commit, the uncommitted files it tested, and any tracked file that
#     changed while it ran.
#
# A user timer runs while you are logged in (loginctl enable-linger makes it run
# when you are not); a night the machine is off or asleep is not made up at boot.
set -uo pipefail
REPO="$(cd "$(dirname "$0")/.." && pwd)"
cd "$REPO" || exit 1
NIGHTLY="${NIGHTLY_DIR:-$REPO/build/nightly}"
UNITS="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
AT="02:30"
HOURS=6
KEEP=14
GIB=$((1024 * 1024))  # kB, as /proc/meminfo and df -k count

# For the timer's service and for `run`: what keeps the sweep out of the way.
PROPS=(Nice=19 IOSchedulingClass=idle OOMScoreAdjust=1000 "UnsetEnvironment=PDK_ROOT PDK"
       "TimeoutStartSec=$((HOURS + 1))h")
TOOLS='openroad|klayout|magic|netgen|yosys|nextpnr-generic|verilator|verilator_bin|iverilog|vvp'
PHYSICAL='openroad|klayout|magic|netgen'
FLOWS='run_sweep\.sh|run_signoff\.sh|efpga_harden\.sh|efpga_block\.sh|run_netlist\.sh|-m librelane'

free_kb() { awk '/^(MemAvailable|SwapFree):/ {n += $2} END {print n}' /proc/meminfo; }
disk_kb() { df -Pk "$1" | awk 'NR == 2 {print $4}'; }

# Processes that pgrep "$@" finds outside this unit's cgroup: someone else's.
others() {
  local self pid
  self="$(cat /proc/self/cgroup)"
  for pid in $(pgrep "$@"); do
    [ "$(cat "/proc/$pid/cgroup" 2>/dev/null)" = "$self" ] ||
      printf '%s(%s) ' "$(cat "/proc/$pid/comm" 2>/dev/null)" "$pid"
  done
}

refusal() {
  local busy
  busy="$(others -x "$TOOLS")$(others -f "$FLOWS")"
  if [ -n "$busy" ]; then echo "busy: $busy"
  elif [ "$(free_kb)" -lt $((8 * GIB)) ]; then echo "memory and swap free: $(($(free_kb) / GIB)) GiB, under 8"
  elif [ "$(disk_kb "$REPO")" -lt $((20 * GIB)) ]; then echo "disk free under the repository: $(($(disk_kb "$REPO") / GIB)) GiB, under 20"
  elif [ -d /nix/store ] && [ "$(disk_kb /nix/store)" -lt $((3 * GIB)) ]; then echo "disk free for /nix/store under 3 GiB"
  fi
}

yield_reason() {  # $1: when the sweep started, in $SECONDS
  local other
  other="$(others -x "$PHYSICAL")$(others -f "$FLOWS")"
  if [ -n "$other" ]; then echo "another run started: $other"
  elif [ "$(free_kb)" -lt $((2 * GIB)) ]; then echo "memory and swap free fell under 2 GiB"
  elif [ $((SECONDS - $1)) -ge $((HOURS * 3600)) ]; then echo "still running after $HOURS hours"
  fi
}

# Everything in this unit but this shell: the sweep and whatever it started,
# whatever process group or session they made for themselves.
stop_sweep() {
  local procs signal p
  procs="/sys/fs/cgroup$(sed -n 's/^0:://p' /proc/self/cgroup)/cgroup.procs"
  for signal in TERM KILL; do
    while read -r p; do [ "$p" = $$ ] || kill "-$signal" "$p" 2>/dev/null; done < "$procs"
    sleep 20
  done
}

# The night's REPORT, a line of history.tsv, latest, a notification, the pruning.
finish() {  # $1: the night's directory; $2: why it did not run or stopped, or empty
  local dir="$1" why="$2" res="$1/results.tsv" prev="" d n=0 pass=0 fail=0 skip=0 verdict
  for d in $(ls -1d "$NIGHTLY"/20*/ 2>/dev/null); do
    [ "${d%/}" != "$dir" ] && [ -s "$d/results.tsv" ] && prev="${d%/}"
  done
  if [ -s "$res" ]; then
    n=$(grep -c . "$res"); pass=$(grep -c $'\tPASS' "$res"); skip=$(grep -c $'\tSKIP\t' "$res")
    fail=$((n - pass - skip))
  fi
  case "$why" in
    "") if [ "$fail" -eq 0 ] && [ "$pass" -gt 0 ]; then verdict="NIGHTLY PASS $pass steps"
        else verdict="NIGHTLY FAIL $fail of $n: $(awk -F'\t' '$2 !~ /^(PASS|SKIP)/ {printf "%s ", $1}' "$res" 2>/dev/null)"
        fi
        [ "$skip" -eq 0 ] || verdict="$verdict, $skip skipped: $(awk -F'\t' '$2 == "SKIP" {printf "%s ", $1}' "$res")" ;;
    SKIPPED*) verdict="NIGHTLY $why" ;;
    *) verdict="NIGHTLY STOPPED after $n steps ($pass pass, $fail fail): $why" ;;
  esac
  {
    echo "$verdict"
    if [ -n "$prev" ] && [ -s "$res" ]; then
      echo "newly failing, passed on $(basename "$prev"): $(awk -F'\t' 'NR == FNR {if ($2 == "PASS") ok[$1]; next}
        $2 !~ /^(PASS|SKIP)/ && ($1 in ok) {printf "%s ", $1}' "$prev/results.tsv" "$res")"
      echo "fixed since $(basename "$prev"): $(awk -F'\t' 'NR == FNR {if ($2 !~ /^(PASS|SKIP)/) bad[$1]; next}
        $2 == "PASS" && ($1 in bad) {printf "%s ", $1}' "$prev/results.tsv" "$res")"
    fi
    [ -f "$dir/tree" ] && cat "$dir/tree"
    if grep -q '^=* SWEEP SUMMARY' "$dir/sweep.out" 2>/dev/null; then
      echo; sed -n '/^=* SWEEP SUMMARY/,$p' "$dir/sweep.out"
    elif [ -s "$dir/sweep.out" ]; then  # stopped: the steps it ran, and the one it was in
      echo; awk -F'\t' '{printf "%-26s %-14s %6s\n", $1, $2, $3}' "$res" 2>/dev/null
      echo "stopped in: $(sed -n 's/^=== \[[0-9:]*\] //p' "$dir/sweep.out" | tail -n 1)"
    fi
  } > "$dir/REPORT"
  printf '%s\t%s\n' "$(basename "$dir")" "$verdict" >> "$NIGHTLY/history.tsv"
  ln -sfn "$(basename "$dir")" "$NIGHTLY/latest"
  case "$verdict" in
    "NIGHTLY FAIL"*|"NIGHTLY STOPPED"*)
      notify-send -a mosaic "MOSAIC nightly" "$verdict — $dir/REPORT" 2>/dev/null || true ;;
  esac
  ls -1d "$NIGHTLY"/20*/ 2>/dev/null | head -n -"$KEEP" | while read -r d; do rm -rf -- "$d"; done
  echo "$verdict"
}

sweep() {
  local only="" dir why head before after pid start rc
  [ "${1:-}" = --only ] && only="${2:-}"
  # Never inside a sweep: its pytest step runs in this unit's cgroup.
  if [ -n "${MOSAIC_NIGHTLY_SWEEP:-}" ]; then
    echo "nightly.sh sweep inside the sweep of $MOSAIC_NIGHTLY_SWEEP" >&2
    return 2
  fi
  # stop_sweep ends every process in this cgroup: never a terminal's.
  if ! grep -q '/mosaic-nightly[^/]*\.service$' /proc/self/cgroup; then
    echo "nightly.sh sweep runs only in its own unit: scripts/nightly.sh run" >&2
    return 2
  fi
  dir="$NIGHTLY/$(date +%F_%H%M%S)"
  mkdir -p "$dir" || return 1
  export MOSAIC_NIGHTLY_SWEEP="$dir"
  exec 9>"$NIGHTLY/.lock"
  if ! flock -n 9; then finish "$dir" "SKIPPED: another nightly sweep holds $NIGHTLY/.lock"; return 0; fi
  why="$(refusal)"
  if [ -n "$why" ]; then finish "$dir" "SKIPPED: $why"; return 0; fi

  head="$(git rev-parse --short HEAD)"
  before="$(git --no-optional-locks status --porcelain)"
  printf 'tree: %s, %s uncommitted file(s) tested as they were\nstarted %s\n' \
    "$head" "$(printf '%s' "$before" | grep -c .)" "$(date '+%F %H:%M')" > "$dir/tree"
  export PATH="/nix/var/nix/profiles/default/bin:$PATH"  # a unit's PATH has no nix
  unset PDK_ROOT PDK
  SWEEP_LOGS="$dir" nix develop .#sim --command scripts/run_sweep.sh ${only:+--only "$only"} \
    > "$dir/sweep.out" 2>&1 &
  pid=$! start=$SECONDS why=""
  while kill -0 "$pid" 2>/dev/null; do
    sleep 30
    why="$(yield_reason "$start")"
    if [ -n "$why" ]; then stop_sweep; break; fi
  done
  wait "$pid"; rc=$?
  printf 'ended %s, after %s min, exit %s\n' "$(date '+%F %H:%M')" $(((SECONDS - start) / 60)) "$rc" >> "$dir/tree"
  after="$(git --no-optional-locks status --porcelain)"
  [ "$before" = "$after" ] || { echo "tracked or untracked files changed while it ran:";
    diff <(printf '%s\n' "$before") <(printf '%s\n' "$after") | grep '^[<>]'; } >> "$dir/tree"
  finish "$dir" "$why"
  [ -z "$why" ] && [ "$rc" -eq 0 ]
}

units() {
  printf '### %s/mosaic-nightly.service\n[Unit]\nDescription=MOSAIC-SoC nightly regression sweep (%s)\n\n[Service]\nType=oneshot\nExecStart=%s sweep\n' \
    "$UNITS" "$REPO/scripts/nightly.sh" "$REPO/scripts/nightly.sh"
  printf '%s\n' "${PROPS[@]}"
  printf '\n### %s/mosaic-nightly.timer\n[Unit]\nDescription=MOSAIC-SoC nightly regression sweep at %s\n\n[Timer]\nOnCalendar=*-*-* %s:00\n# A night missed is not made up at boot, as you start work.\nPersistent=false\n\n[Install]\nWantedBy=timers.target\n' \
    "$UNITS" "$AT" "$AT"
}

main() {
  case "${1:-}" in
    install)
      mkdir -p "$UNITS" || return 1
      units | awk -v dir="$UNITS" '/^### / {out = dir "/" substr($0, length(dir) + 6); next} {print > out}'
      systemctl --user daemon-reload && systemctl --user enable --now mosaic-nightly.timer &&
        systemctl --user list-timers mosaic-nightly.timer --no-pager ;;
    uninstall)
      systemctl --user disable --now mosaic-nightly.timer
      rm -f -- "$UNITS/mosaic-nightly.service" "$UNITS/mosaic-nightly.timer"
      systemctl --user daemon-reload ;;
    run)
      shift
      local props=() p
      for p in "${PROPS[@]}"; do props+=(-p "$p"); done
      systemd-run --user --unit=mosaic-nightly-now --collect --no-block --service-type=oneshot \
        "${props[@]}" "$REPO/scripts/nightly.sh" sweep "$@" &&
        echo "started; scripts/nightly.sh status shows it and the log to follow" ;;
    status)
      systemctl --user list-timers mosaic-nightly.timer --no-pager 2>/dev/null | grep -q mosaic-nightly &&
        systemctl --user list-timers mosaic-nightly.timer --no-pager || echo "timer: not installed (scripts/nightly.sh install)"
      for p in mosaic-nightly mosaic-nightly-now; do  # a oneshot runs as "activating"
        case "$(systemctl --user show -p ActiveState --value "$p" 2>/dev/null)" in
          active|activating) echo "running: $p, log $(ls -1d "$NIGHTLY"/20*/ | tail -n 1)sweep.out" ;;
        esac
      done
      [ -f "$NIGHTLY/latest/REPORT" ] && { echo; echo "$NIGHTLY/latest/REPORT:"; sed -n '1,6p' "$NIGHTLY/latest/REPORT"; }
      [ -f "$NIGHTLY/history.tsv" ] && { echo; tail -n 7 "$NIGHTLY/history.tsv"; }
      return 0 ;;
    units) units ;;
    sweep) shift; sweep "$@" ;;
    *) sed -n '5,11p' "$0"; return 2 ;;
  esac
}

# On one line, so bash has read it before main runs: editing this file during a
# night's run cannot change what that run executes.
main "$@"; exit $?
