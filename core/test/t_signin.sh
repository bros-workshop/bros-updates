#!/usr/bin/env bash
. "$(dirname "$0")/../../tools/testguard.sh"  # test guard: docs/TEST-GUARD.md
# bro signin against a local stand-in for the check page: online, a network that redirects to its sign-in page,
# a network that serves its own page, nothing answering. One request per run; never a real network, never a browser.
T_NAME=signin
. "$(dirname "$0")/lib.sh"
set -u
REPO=$(cd "$(dirname "$0")/../.." && pwd)
t_world signin
PORT_FILE=$W/port
python3 -I - "$PORT_FILE" "$W/hits" <<'PY' &
import http.server, sys
port_file, hits = sys.argv[1], sys.argv[2]
class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self):
        open(hits, "a").write(self.path + "\n")
        if self.path == "/online":
            self.send_response(200); self.end_headers(); self.wfile.write(b"NetworkManager is online\n")
        elif self.path == "/portal-redirect":
            self.send_response(302); self.send_header("Location", "http://portal.example/login?x=1"); self.end_headers()
        else:
            self.send_response(200); self.end_headers(); self.wfile.write(b"<html>Welcome to Hotel Wi-Fi</html>")
s = http.server.HTTPServer(("127.0.0.1", 0), H)
open(port_file, "w").write(str(s.server_address[1]))
s.serve_forever()
PY
SRV=$!
trap 'kill $SRV 2>/dev/null' EXIT
for _ in $(seq 50); do [ -s "$PORT_FILE" ] && break; sleep 0.1; done
P=$(cat "$PORT_FILE")
B="$REPO/core/libexec/bro-signin"
run() { BROS_SIGNIN_PROBE="$1" HYPRBRO_NO_LIVE=1 python3 -I "$B"; }

out=$(run "http://127.0.0.1:$P/online"); rc=$?
check "online: exit 0" test $rc -eq 0
check "online: says no sign-in page needed" grep -q 'already online' <<<"$out"
check_not "online: opens nothing" grep -q 'would open' <<<"$out"

out=$(run "http://127.0.0.1:$P/portal-redirect"); rc=$?
check "redirecting network: exit 0" test $rc -eq 0
check "redirecting network: opens where it points" grep -qF '(would open http://portal.example/login?x=1)' <<<"$out"

out=$(run "http://127.0.0.1:$P/intercepted"); rc=$?
check "intercepting network: opens the check address so the network can show its page" grep -qF "(would open http://127.0.0.1:$P/intercepted)" <<<"$out"

check "exactly one request per run" test "$(wc -l < "$W/hits")" -eq 3

kill $SRV 2>/dev/null; wait $SRV 2>/dev/null
out=$(run "http://127.0.0.1:$P/online"); rc=$?
check "nothing answering: exit 1" test $rc -eq 1
check "nothing answering: names the unreachable service" grep -qF "Couldn't reach Arch Linux's server." <<<"$out"
check_not "nothing answering: does not rule out other connections" grep -qF "isn't reaching the internet" <<<"$out"
check_not "nothing answering: opens nothing" grep -q 'would open' <<<"$out"
check_not "takes no options" python3 -I "$B" --json
t_done
