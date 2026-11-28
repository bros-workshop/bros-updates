#!/usr/bin/env bash
# `bro install` never fails silently (integrator incident 2026-11-25 06:57: exit 2, no output): whatever stops it
# says where (file:line), during which step, and which command — a failing tool, a runtime error inside a
# sourced library function, a syntax error in the library.
T_NAME=errtrap
. "$(dirname "$0")/lib.sh"
set -u
t_world errtrap
printf '#!/usr/bin/env bash\nexit 3\n' >"$R/core/libexec/bro-pin"     # a move the installer calls with >/dev/null
"$R/bin/bro" install --only nothing --no-packages --no-root >"$W/o1" 2>&1; rc=$?
check "a failing command deep in the installer: exit $rc (non-zero)" test "$rc" -ne 0
check "  …and it says where and what ran" grep -Eq "bro install: stopped \(exit 3\) at .*core/libexec/bro-install:[0-9]+ — while running: .*pin allow" "$W/o1"
check "  …and what to do next" grep -q "Fix it and run bro install again (it resumes)" "$W/o1"

t_world errtrap2
printf '\nbro_registry_sync_holds() { local x; x=$(cat /nonexistent/file); }\n' >>"$R/core/lib/hooks.sh"   # runtime error in the library
"$R/bin/bro" install --only nothing --no-packages --no-root >"$W/o2" 2>&1; rc=$?
check "a runtime error inside a sourced library function: exit $rc" test "$rc" -ne 0
check "  …named with the library's file:line" grep -Eq "stopped \(exit 1\) at .*core/lib/hooks.sh:[0-9]+ — while running: .*cat /nonexistent/file" "$W/o2"

t_world errtrap3
printf '\nbroken() { if then; }\n' >>"$R/core/lib/hooks.sh"   # a syntax error in the library
"$R/bin/bro" install --only nothing --no-packages --no-root >"$W/o3" 2>&1; rc=$?
check "a syntax error in the library: exit $rc, and bash's message is on screen" bash -c "[ $rc -ne 0 ] && grep -q 'syntax error' '$W/o3'"

t_world errtrap4
"$R/bin/bro" install --only nothing --no-packages --no-root >"$W/o4" 2>&1; rc=$?
check "a clean install says nothing about stopping (rc=$rc)" bash -c "[ $rc -eq 0 ] && ! grep -q 'stopped (exit' '$W/o4'"
t_done
