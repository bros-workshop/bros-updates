#!/usr/bin/env bash
. "$(dirname "$0")/../../tools/testguard.sh"  # test guard: docs/TEST-GUARD.md
# The boot log's helper, with stand-ins for Plymouth, PID 1 and the journal: what it says about each part, and that it
# ends with the splash.
set -uo pipefail
here="$(cd "$(dirname "$0")/.." && pwd)"
box=$(mktemp -d "${TMPDIR:-/tmp}/boot-metrics.XXXXXX")
trap 'rm -rf -- "$box"' EXIT
mkdir "$box/bin"
cat > "$box/bin/plymouth" <<'S'
#!/usr/bin/env bash
# Gone after 40 questions, as the splash is once the PC is ready.
echo x >> "$BOX/asked"
(($(wc -l < "$BOX/asked") < 40)) || exit 1
[[ "${2:-}" == --status=* ]] && printf '%s\n' "${2#--status=}" >> "$BOX/said"
exit 0
S
cat > "$box/bin/systemctl" <<'S'
#!/usr/bin/env bash
printf '%s\n' NInstalledJobs=214 NJobs=71 NFailedUnits=1 FirmwareTimestampMonotonic=11354000 LoaderTimestampMonotonic=3642000 \
    InitRDTimestampMonotonic=684000 UserspaceTimestampMonotonic=2118000
S
cat > "$box/bin/journalctl" <<'S'
#!/usr/bin/env bash
entry() { printf '__CURSOR=c%s\n__MONOTONIC_TIMESTAMP=%s\nMESSAGE_ID=%s\nUNIT=%s\nMESSAGE=%s\n%s\n\n' "$1" "$@"; }
begin=7d4958e842da4a758f6c1cdc7b36dcc5 done=39f53479d3a045ac8e11786248231fbf bad=be02cf6855d2428ba40df7e9d022f03d
trap 'echo ended >> "$BOX/follower"; exit' TERM
if [[ "$*" == *--after-cursor=* ]]; then   # the second reader, once the log is on the disk
    printf '%s\n' "$*" > "$BOX/after"
    entry 2695000 $done quick.service "Finished Quick Thing." JOB_RESULT=done
    entry 2700000 $done slow.service "Finished Slow Thing." JOB_RESULT=done
    entry 2750000 $begin 'systemd-fsck@dev-disk-by\x2duuid-1.service' "Starting File System Check..." JOB_TYPE=start
    entry 2790000 $done 'systemd-fsck@dev-disk-by\x2duuid-1.service' "Finished File System Check." JOB_RESULT=done
    entry 2800000 $begin 'systemd-fsck@dev-disk-by\x2duuid-2.service' "Starting File System Check..." JOB_TYPE=start
    sleep 60 & wait
fi
entry 2200000 $begin initrd-switch-root.service "Starting Switch Root..." JOB_TYPE=start
entry 2280000 $begin home.mount "Mounting /home..." JOB_TYPE=start
entry 2300000 $done home.mount "Mounted /home." JOB_RESULT=done
entry 2400000 $begin slow.service "Starting Slow Thing..." JOB_TYPE=start
entry 2410000 $begin broken.service "Starting Backup Drive..." JOB_TYPE=start
entry 2500000 $bad broken.service "Failed to start Backup Drive." JOB_RESULT=failed
entry 2510000 $bad later.service "Dependency failed for Later." JOB_RESULT=dependency
for i in $(seq 40); do
    entry 2600000 $begin "part-number-$i.service" "Starting $i..." JOB_TYPE=start
    entry 2650000 $done "part-number-$i.service" "Finished $i." JOB_RESULT=done
done
sleep 1.5
entry 2690000 $begin quick.service "Starting Quick Thing..." JOB_TYPE=start
touch "$BOX/flushed"
sleep 60 & wait
S
printf '#!/usr/bin/env bash\nexit 1\n' > "$box/bin/udevadm"
chmod +x "$box"/bin/*
export BOX="$box" PATH="$box/bin:$PATH"
# A screen that Intel's driver took over from the firmware: the console never drew on it, so it holds an old frame.
printf 'NAME="BrOS"\nBROS_VERSION="2027.1.0"\nBROS_CODENAME="Test"\n' > "$box/release"
mkdir -p "$box/screens/fb0" "$box/consoles/vtcon0" "$box/dev"
echo i915drmfb > "$box/screens/fb0/name"; echo 64 > "$box/screens/fb0/stride"; echo 16,32 > "$box/screens/fb0/virtual_size"
echo "(S) dummy device" > "$box/consoles/vtcon0/name"
head -c 2048 /dev/zero | tr '\0' x > "$box/dev/fb0"
sed -e "s#^screens=.*#screens=$box/screens#; s#^consoles=.*#consoles=$box/consoles#; s#^devices=.*#devices=$box/dev#; s#^flushed=.*#flushed=$box/flushed#; s#^release=.*#release=$box/release#" \
    "$here/plymouth/boot-metrics" > "$box/boot-metrics"
if grep -q '=/dev$' "$box/boot-metrics"; then echo "FAIL the test would write to the real screen"; exit 1; fi
timeout 30 bash "$box/boot-metrics"
ended=$?
fails=0
check() { if "${@:2}" > /dev/null; then echo "ok   $1"; else echo "FAIL $1"; fails=$((fails + 1)); fi; }
said() { grep -E -- "$1" "$box/said"; }
short() { ! awk 'length > 250' "$box/said" | grep .; }
gone() { sleep 0.3; [ "$(wc -l < "$box/follower")" -eq 2 ]; }
check "it ends with the splash" [ "$ended" -eq 0 ]
check "and so do its journal readers" gone
check "every line fits one of Plymouth's messages" short
check "a reading has all its fields" said '^hyprbro:now [0-9]+\|([^|]*\|){8}143\|214\|1\|$'
check "when a part began and was ready" said '^hyprbro:part .*home\.mount,2280,2300'
check "all of them, over several lines" [ "$(grep -o 'part-number-[0-9]*' "$box/said" | sort -u | wc -l)" -eq 40 ]
check "what is still starting" said '^hyprbro:wait slow\.service,2400$'
check "it goes on from the last entry once the log is on the disk" grep -F -- '--after-cursor=c2690000 ' "$box/after"
check "so what ends after that counts as ready" said '^hyprbro:part .*slow\.service,2400,2700'
check "and was never listed as still starting because the log had just moved" [ "$(said '^hyprbro:wait .*quick' | wc -l)" -eq 0 ]
check "and the list has only what still starts, without its long number" [ "$(grep '^hyprbro:wait' "$box/said" | tail -n 1)" = "hyprbro:wait systemd-fsck,2800" ]
check "what failed, by its own name" said '^hyprbro:fail broken\.service\|Backup Drive$'
check "once, and not what only waited for it" [ "$(grep -c '^hyprbro:fail' "$box/said")" -eq 1 ]
check "how long came before" said '^hyprbro:took FIRMWARE 7\.71   MENU 3\.64   KERNEL 0\.68   EARLY START 1\.43$'
check "the frame from before the graphics driver is gone" cmp "$box/dev/fb0" <(head -c 2048 /dev/zero)
check "this BrOS by its number, and the kernel by its number alone" said '^hyprbro:fact BrOS 2027\.1\.0    Linux [0-9.]+    '
mark=$(sed -n "s/^ *grep -Fxq '\(# HyprBro [^']*\)' \"\$METRICS_SERVICE\"\$/\1/p" "$here/hooks/install-root")
check "the installer knows its service again on the next update" grep -Fx -- "${mark:-no mark in install-root}" "$here/plymouth/hyprbro-boot-metrics.service"
echo "$fails failed"
exit "$((fails > 0))"
