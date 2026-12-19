#!/usr/bin/env bash
# core/test/quiet/netjail.sh RECORD_DIR COMMAND [ARGS...]
#
# Runs COMMAND with no way to reach any real network, and records everything it tries (core/test/quiet/README.md).
#   - new user, mount and network namespaces: the only interfaces are loopback and a "dummy" interface, which is
#     connected to nothing (a dummy device discards what it is given). There is no veth, bridge or tunnel to the host,
#     so no packet can leave this namespace whatever the program does.
#   - nftables in the namespace rewrites every non-loopback TCP/UDP destination to the local recorder (netrec.py);
#     DNS to any server lands on the recorder's resolver. /etc/resolv.conf is replaced by "nameserver 127.0.0.1".
#   - the host's own resolver and other systemd sockets (/run/systemd: resolved's varlink, machined, nscd) are
#     covered with an empty tmpfs, so a name lookup cannot be handed to a host service that would do it for us.
#   - all of /run is covered with an empty tmpfs and checked to hold no socket (the caller binds what it needs
#     elsewhere, e.g. the parent Wayland socket into its runtime dir under /tmp).
#   - a self-test runs first and must pass: a name lookup, a plain HTTP request, a TLS hello to a literal address
#     and a UDP datagram must all land in the record, and the host resolver socket must be gone.
# Writes RECORD_DIR/net.jsonl (everything after the self-test), RECORD_DIR/selftest.jsonl, RECORD_DIR/jail.txt.
# Extra bind mounts: QUIET_BIND="SRC:DST SRC:DST" (e.g. the parent Wayland socket) are applied before covering.
{
set -uo pipefail
here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
rec=${1:?record dir}; shift
[ $# -gt 0 ] || { echo "netjail: no command" >&2; exit 64; }
mkdir -p "$rec"
rec=$(cd "$rec" && pwd)

if [ -z "${QUIET_JAIL_INNER:-}" ]; then
    uid=$(id -u) gid=$(id -g)
    exec unshare --user --map-root-user --mount --net \
        env QUIET_JAIL_INNER=1 QUIET_UID="$uid" QUIET_GID="$gid" bash "${BASH_SOURCE[0]}" "$rec" "$@"
fi

die() { echo "netjail: $*" >&2; echo "FAIL: $*" >> "$rec/jail.txt"; exit 3; }
: > "$rec/jail.txt"
note() { echo "$*" >> "$rec/jail.txt"; }

# ---- filesystem: binds the caller asked for, then cover the host's sockets
for pair in ${QUIET_BIND:-}; do
    src=${pair%%:*} dst=${pair#*:}
    [ -e "$dst" ] || : > "$dst"
    mount --bind "$src" "$dst" || die "bind $src -> $dst"
done
# all of /run: the host resolver (resolved's varlink socket), nscd, avahi, the system bus, the real /run/user and
# every other host socket there would let a lookup or request be made for us outside this namespace
mount -t tmpfs -o mode=0755 none /run || die "cannot cover /run"
mkdir -p "/run/user/$QUIET_UID" && chown "$QUIET_UID:$QUIET_GID" "/run/user/$QUIET_UID" 2>/dev/null; chmod 0700 "/run/user/$QUIET_UID"
[ -z "$(find /run -type s 2>/dev/null)" ] || die "host sockets are still visible under /run: $(find /run -type s | head -3)"
if [ -n "${QUIET_MASK_DEVICES:-}" ]; then  # host devices a desktop bed must not reach (the audio lane's reach.sh list)
    for d in /dev/snd /dev/input /dev/bus/usb /sys/class/rfkill /sys/class/backlight /sys/class/leds; do
        [ -d "$d" ] && { mount -t tmpfs -o ro none "$d" || die "cannot mask $d"; }
    done
    for f in /dev/rfkill /dev/uinput /dev/hidraw* /dev/video*; do
        [ -e "$f" ] && { mount --bind /dev/null "$f" || die "cannot mask $f"; }
    done
    note "host devices masked: /dev/{snd,input,bus/usb,rfkill,uinput,hidraw*,video*}, /sys/class/{rfkill,backlight,leds}"
fi
printf 'nameserver 127.0.0.1\noptions timeout:1 attempts:1\n' > "$rec/resolv.conf"
mount --bind "$rec/resolv.conf" /etc/resolv.conf || die "cannot replace /etc/resolv.conf"
# nsswitch: drop the host-service modules (they would fail closed anyway with /run/systemd covered)
sed -E 's/^hosts:.*/hosts: files myhostname dns/' /etc/nsswitch.conf > "$rec/nsswitch.conf"
mount --bind "$rec/nsswitch.conf" /etc/nsswitch.conf || die "cannot replace /etc/nsswitch.conf"

# ---- network: loopback + a dummy that leads nowhere; everything non-local goes to the recorder
ip link set lo up || die "lo"
ip link add quiet0 type dummy || die "dummy"
ip link set quiet0 up
ip addr add 10.255.0.1/24 dev quiet0
ip -6 addr add fd51:7e7e::1/64 dev quiet0 nodad
ip route add default dev quiet0 || die "route"
ip -6 route add default dev quiet0 || die "route6"
nft -f - <<'NFT' || die "nftables"
table ip quiet {
    set seen { type ipv4_addr . inet_proto . inet_service; flags dynamic; }
    chain out {
        type nat hook output priority -100;
        ip daddr 127.0.0.0/8 return
        meta l4proto { tcp, udp } add @seen { ip daddr . meta l4proto . th dport }
        udp dport 53 redirect to :53
        meta l4proto tcp redirect to :9443
        meta l4proto udp redirect to :9443
    }
}
table ip6 quiet {
    set seen { type ipv6_addr . inet_proto . inet_service; flags dynamic; }
    chain out {
        type nat hook output priority -100;
        ip6 daddr ::1 return
        meta l4proto { tcp, udp } add @seen { ip6 daddr . meta l4proto . th dport }
        meta l4proto tcp redirect to :9443
        meta l4proto udp redirect to :9443
    }
}
NFT

# ---- what this namespace can reach: prove it before anything runs
# (netlink, not /sys/class/net: the inherited sysfs mount still shows the host's interfaces)
links=$(ip -o link show | awk -F': ' '{print $2}' | sed 's/@.*//' | sort | tr '\n' ' ')
note "interfaces in this namespace: $links"
[ "$links" = "lo quiet0 " ] || die "unexpected interfaces: $links"
[[ $(ip -d link show quiet0) == *dummy* ]] || die "quiet0 is not a dummy device"
[ ! -e /run/systemd/resolve/io.systemd.Resolve ] || die "the host resolver socket is visible"
[ ! -e /run/dbus/system_bus_socket ] || die "the host system bus is visible"
note "routes: $(ip route | tr '\n' ';') $(ip -6 route | tr '\n' ';')"
note "all of /run covered by an empty tmpfs (no host socket: resolver, nscd, avahi, system bus, /run/user)"

python3 -I "$here/netrec.py" "$rec/selftest.jsonl" "$rec/.ready" &
recpid=$!
for _ in $(seq 50); do [ -e "$rec/.ready" ] && break; sleep 0.1; done
[ -e "$rec/.ready" ] || die "recorder did not start"
python3 -I - <<'PY' || die "self-test client failed"
import socket, ssl, urllib.request
try:
    urllib.request.urlopen("http://selftest-http.quiet.invalid/probe", timeout=3).read()
except Exception:
    pass
ctx = ssl.create_default_context()
try:
    with socket.create_connection(("192.0.2.7", 443), timeout=3) as s:
        ctx.wrap_socket(s, server_hostname="selftest-tls.quiet.invalid")
except Exception:
    pass
socket.socket(socket.AF_INET, socket.SOCK_DGRAM).sendto(b"x" * 9, ("198.51.100.9", 123))
try:
    socket.create_connection(("2001:db8::7", 80), timeout=3).close()
except Exception:
    pass
PY
sleep 1
python3 -I - "$rec/selftest.jsonl" <<'PY' || die "self-test: the recorder did not see everything (see selftest.jsonl)"
import json, sys
rows = [json.loads(l) for l in open(sys.argv[1])]
def has(**kw): return any(all(r.get(k) == v for k, v in kw.items()) for r in rows)
need = [dict(kind="dns", name="selftest-http.quiet.invalid"), dict(kind="tcp", host="selftest-http.quiet.invalid"),
        dict(kind="tcp", dst="192.0.2.7", sni="selftest-tls.quiet.invalid"), dict(kind="tcp", dst="2001:db8::7", port=80)]
missing = [n for n in need if not has(**n)]
if missing:
    print("missing:", missing, file=sys.stderr); sys.exit(1)
PY
seen=$(nft list set ip quiet seen)   # (not piped into grep -q: with pipefail, grep's early exit fails nft by SIGPIPE)
grep -q '198.51.100.9 . udp . 123' <<<"$seen" || die "self-test: nftables did not record the UDP destination"
nft flush set ip quiet seen; nft flush set ip6 quiet seen
note "self-test: name lookup, HTTP Host, TLS server name to a literal IPv4 address, UDP, IPv6 TCP all recorded; nothing forwarded"
kill "$recpid" 2>/dev/null; wait "$recpid" 2>/dev/null
rm -f "$rec/.ready"

# ---- the real recorder, then the command as our own uid (second user namespace maps back)
python3 -I "$here/netrec.py" "$rec/net.jsonl" "$rec/.ready" &
recpid=$!
for _ in $(seq 50); do [ -e "$rec/.ready" ] && break; sleep 0.1; done
[ -e "$rec/.ready" ] || die "recorder did not start"
rm -f "$rec/.ready"
unshare --user --map-user="$QUIET_UID" --map-group="$QUIET_GID" -- "$@"
rc=$?
sleep 1
{ nft list set ip quiet seen; nft list set ip6 quiet seen; } > "$rec/nft-seen.txt" 2>&1
# nothing the bed started may have put a socket under /run (its buses live in its own runtime dir)
left=$(find /run -type s 2>/dev/null)
if [ -n "$left" ]; then note "FAIL: sockets appeared under /run during the run: $(echo "$left" | head -3 | tr '\n' ' ')"; rc=3; fi
kill "$recpid" 2>/dev/null; wait "$recpid" 2>/dev/null
exit "$rc"
}
