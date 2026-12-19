#!/usr/bin/env bash
# dryrun.sh MODE REPORT ARGS... — `bro install|uninstall|update --dry-run`: run the real thing in a jail
# that cannot change the system, then report every file it would write/replace/delete (as a diff) and
# every command it would run.
#
# The jail (no root needed; Linux user + mount namespaces):
#   * overlayfs over $HOME and over the system directories install-root hooks write into (/etc,
#     /etc/pacman.d/hooks, /usr/local/*, /usr/share/{plymouth,sddm}/themes, /var/lib, ...): every write lands
#     in a throwaway upper dir in /var/tmp/hyprbro-dry.*; the real files are only ever read
#   * fresh tmpfs over $XDG_RUNTIME_DIR, /run/dbus and /tmp: the live Hyprland socket, the session and
#     system D-Bus, PipeWire etc. are simply not there; HYPRLAND_INSTANCE_SIGNATURE/WAYLAND_DISPLAY/DISPLAY unset
#   * shims first on PATH for commands with outside effects (sudo, pacman -S, systemctl, hyprctl,
#     notify-send, mkinitcpio, plymouth-set-default-theme, ...): they log "would run" and succeed;
#     read-only pacman queries (-Q, -T, -Si) go to the real pacman
#   * user steps run as you (a nested namespace maps you back to your uid); the root step runs as the
#     namespace's root, so install-root hooks write into the /etc and /usr overlays as if they were root
# Not covered: commands called by absolute path (/usr/bin/systemctl) bypass the shims (but still cannot
# reach a hidden socket), network access is not blocked, /boot is not overlaid (unreadable to users), and
# namespace root cannot read host-private files or overwrite root-owned lower files in place. Hooks can
# read accessible inputs and rename a replacement inside an overlaid directory. A failing phase leaves
# a partial report and a nonzero exit status.
set -uo pipefail
mode="$1" report="$2"
shift 2
: "${HYPRBRO_ROOT:?}"
# your real ids (inside the jail's first namespace `id -u` says 0)
uid="${HYPRBRO_REAL_UID:-$(id -u)}" gid="${HYPRBRO_REAL_GID:-$(id -g)}"
export HYPRBRO_REAL_UID="$uid" HYPRBRO_REAL_GID="$gid"

# ----------------------------------------------------------------------------------------- inside the jail
if [ "${1:-}" = __inner ]; then
    shift
    jail="$1"
    shift
    set -e
    # every overlay takes its lower dir from a recursive bind of the real / (overlays can't stack deeper
    # than 2, so /etc/pacman.d/hooks must not see the /etc overlay underneath it)
    mkdir -p "$jail/real"
    mount --rbind / "$jail/real"
    ovl() { # DIR NAME
        mkdir -p "$jail/$2/upper" "$jail/$2/work"
        mount -t overlay overlay -o "lowerdir=$jail/real$1,upperdir=$jail/$2/upper,workdir=$jail/$2/work,userxattr" "$1"
    }
    # $HOME as a whole. System dirs one by one: in a user namespace even "root" may not write into a
    # directory owned by the real root, but an overlay's top directory is its (writable) upper dir, so
    # every directory an install-root hook writes into gets its own overlay (parents first).
    ovl "$HOME" home
    echo "home $HOME" >"$jail/mounts"
    n=0
    for d in /etc /etc/boot /etc/boot/hooks /etc/boot/hooks/post.d /etc/pam.d /etc/pacman.d /etc/pacman.d/hooks /etc/default /etc/sddm.conf.d /etc/plymouth /etc/systemd/system \
        /etc/systemd/user /etc/udev/rules.d /etc/modprobe.d /etc/mkinitcpio.conf.d /etc/environment.d /etc/xdg \
        /usr/local /usr/local/bin /usr/local/lib /usr/local/share /usr/share /usr/share/plymouth /usr/share/plymouth/themes \
        /usr/share/sddm /usr/share/sddm/themes /usr/share/wayland-sessions /usr/share/icons /usr/share/fonts \
        /usr/share/backgrounds /usr/lib/systemd/system /usr/lib/systemd/user /var/lib \
        $(find "$jail/real/etc" "$jail/real/usr/local" "$jail/real/usr/share" "$jail/real/var/lib" -maxdepth 3 -type d -name '*hyprbro*' \
            -exec find {} -type d \; 2>/dev/null | sed "s|^$jail/real||" | awk '{ print length, $0 }' | sort -n | cut -d' ' -f2-); do
        # (a previous HyprBro install leaves root-owned dirs like /etc/hyprbro or /var/lib/hyprbro/backup/*:
        #  they get their own overlay too, parents first)
        [ -d "$d" ] && [ -r "$d" ] && [ -x "$d" ] || continue
        n=$((n + 1))
        if ovl "$d" "sys$n" 2>/dev/null; then echo "sys$n $d" >>"$jail/mounts"; fi
    done
    rt="${XDG_RUNTIME_DIR:-/run/user/$uid}"
    [ -d "$rt" ] && mount -t tmpfs -o mode=0700 tmpfs "$rt"
    [ -d /run/dbus ] && mount -t tmpfs tmpfs /run/dbus
    mount -t tmpfs tmpfs /tmp
    set +e
    unset HYPRLAND_INSTANCE_SIGNATURE WAYLAND_DISPLAY DISPLAY DBUS_SESSION_BUS_ADDRESS
    export HYPRBRO_DRY_RUN=1 HYPRBRO_IN_JAIL=1 HYPRBRO_NO_LIVE=1 PATH="$jail/shims:$PATH" TMPDIR=/tmp XDG_RUNTIME_DIR="$rt"
    # Fontconfig compares directory identity. Give the unprivileged phase the real
    # read-only font directory, then restore its writable overlay for root hooks.
    mount --bind "$jail/real/usr/share/fonts" /usr/share/fonts
    mount -o remount,bind,ro /usr/share/fonts
    # user phase, as you again (nested namespace maps uid 0 of this one back to your uid)
    unshare --user --map-user="$uid" --map-group="$gid" -- \
        env HYPRBRO_JAIL_ROOT_LIST="$jail/root-request" "$HYPRBRO_ROOT/core/libexec/bro-$mode" "$@"
    echo $? >"$jail/user-rc"
    umount /usr/share/fonts
    # root phase: what the user phase would have run under sudo, now as this namespace's root
    if [ -s "$jail/root-request.sh" ]; then
        echo "==> (dry run) root step for: $(cat "$jail/root-request"), as root inside the jail"
        printf 'would run: sudo %s\n' "$(cat "$jail/root-request.sh")" >>"$jail/commands"
        HYPRBRO_DRY_ROOT_PLAN="$jail/root-plan" bash -c "$(cat "$jail/root-request.sh")"
        echo $? >"$jail/root-rc"
    fi
    exit 0
fi

# ----------------------------------------------------------------------------------------- outside: set up
command -v unshare >/dev/null || { echo "bro --dry-run: needs unshare (util-linux)" >&2; exit 1; }
jail=$(mktemp -d /var/tmp/hyprbro-dry.XXXXXX) || { echo "bro --dry-run: can't create a jail in /var/tmp" >&2; exit 1; }
[ -n "${HYPRBRO_DRY_KEEP:-}" ] || trap 'rmdir "$jail/real" 2>/dev/null; chmod -R u+rwX "$jail" 2>/dev/null; rm -rf --one-file-system "$jail"' EXIT
mkdir -p "$jail/shims"
observations="$jail/observations"
unset HYPRBRO_DRY_SEND_INPUTS HYPRBRO_DRY_NOCTALIA_ACTIVE
no_live=${HYPRBRO_NO_LIVE:-0}
for arg in "$@"; do case "$arg" in --home|--home=*) no_live=1 ;; esac; done
if [[ $no_live != 1 ]]; then
    if [[ -n ${HYPRBRO_DRY_OBSERVATIONS:-} ]]; then
        observations=$HYPRBRO_DRY_OBSERVATIONS
    else
        "$HYPRBRO_ROOT/core/lib/dryrun-observe.sh" "$observations" || exit 1
    fi
    [[ ! -f $observations/noctalia-active ]] || export HYPRBRO_DRY_NOCTALIA_ACTIVE=1
    [[ ! -f $observations/power.json ]] || export HYPRBRO_DRY_SEND_INPUTS="$observations/power.json"
fi
export HYPRBRO_DRY_OBSERVATIONS="$observations"
cat >"$jail/shims/_shim" <<EOF
#!/usr/bin/env bash
name=\${0##*/}
if [ "\$name" = pacman ]; then
    case "\${1:-}" in -Q* | -T* | -Si* | -Ss* | -Sl* | -Sg* | --query | --deptest) exec /usr/bin/pacman "\$@" ;; esac
fi
if [ "\$name" = plymouth-set-default-theme ] && [ "\$#" = 0 ]; then
    exec /usr/bin/plymouth-set-default-theme
fi
if [ "\$name" = systemctl ]; then
    verb="" unit="" quiet=0 user=0
    for a in "\$@"; do
        case "\$a" in is-active|is-enabled) verb=\$a ;; *.service) unit=\$a ;; --quiet|-q) quiet=1 ;; --user) user=1 ;; esac
    done
    if [[ \$user == 1 && -n \$verb && -n \$unit && \$unit != */* ]]; then
        if [[ -f "\$HYPRBRO_DRY_OBSERVATIONS/\$verb.\$unit" ]]; then
            (( quiet )) || echo "\${verb#is-}"
            exit 0
        fi
        if [[ \$verb == is-active ]]; then (( quiet )) || echo inactive; exit 3; fi
        (( quiet )) || echo disabled
        exit 1
    fi
    for a in "\$@"; do case "\$a" in is-active | is-enabled | is-failed) echo inactive; exit 3 ;; status | show | cat | list-units | list-unit-files) exit 0 ;; esac; done
fi
if [ "\$name" = hyprctl ]; then
    if [[ "\$*" == "monitors -j" && -f "\$HYPRBRO_DRY_OBSERVATIONS/monitors.json" ]]; then cat "\$HYPRBRO_DRY_OBSERVATIONS/monitors.json"; exit 0; fi
    for a in "\$@"; do case "\$a" in version | monitors | clients | plugin) [ "\$a" = plugin ] || exit 1 ;; esac; done
fi
printf 'would run: %s\n' "\$name \$*" >>"$jail/commands"
printf '(dry run) would run: %s\n' "\$name \$*" >&2
if [ "\$name" = sudo ]; then printf '%s\n' "\$*" >>"$jail/sudo-requests"; fi
exit 0
EOF
chmod +x "$jail/shims/_shim"
for c in sudo pkexec pacman paru yay makepkg systemctl loginctl hyprctl notify-send gsettings dconf \
    mkinitcpio limine-mkinitcpio limine-update limine-entry-tool plymouth-set-default-theme bootctl grub-mkconfig \
    update-grub udevadm modprobe sysctl reboot poweroff shutdown chsh usermod useradd passwd noctalia qs; do
    [[ $c != plymouth-set-default-theme || -x /usr/bin/plymouth-set-default-theme ]] || continue
    ln -s _shim "$jail/shims/$c"
done
: >"$jail/commands"


echo "Dry run: nothing on this machine changes. Jail: $jail"
nice -n 10 unshare --user --map-root-user --mount --propagation private -- bash "$0" "$mode" "$report" __inner "$jail" "$@"
rc=$?
if (( rc != 0 )); then
    echo "(dry run) the jail exited with $rc before the plan was complete" >&2
    exit "$rc"
fi
user_rc=$(cat "$jail/user-rc") || exit 1
rc=$user_rc
root_status=""
if [ -s "$jail/root-request.sh" ]; then
    root_rc=$(cat "$jail/root-rc") || exit 1
    root_status=" Root phase exited $root_rc."
    if (( rc == 0 )); then rc=$root_rc; fi
fi
phase_error=""
if (( rc != 0 )); then phase_error="Incomplete plan. User phase exited $user_rc.$root_status"; fi

# ----------------------------------------------------------------------------------------- report
stamp=$(date +%Y%m%d-%H%M%S)
[ -n "$report" ] || report="${XDG_CACHE_HOME:-$HOME/.cache}/hyprbro/dry-run-$stamp.txt"
mkdir -p "$(dirname "$report")"
python3 -I - "$jail" "$HOME" "$report" "$mode $*" "$phase_error" <<'PY' || exit 1
import os, stat, subprocess, sys, hashlib
jail, home, report, what, phase_error = sys.argv[1:]
roots = [l.split(" ", 1) for l in open(os.path.join(jail, "mounts")).read().splitlines() if " " in l]
NOISE = ("/.cache/hyprbro/tmp/", "/__pycache__/", "/.local/state/hyprbro/install/", ".hyprbro-new.")  # relative to each root
out = []
counts = {"new": 0, "changed": 0, "deleted": 0, "replaced dir": 0}

def is_whiteout(st):
    return stat.S_ISCHR(st.st_mode) and os.major(st.st_rdev) == 0 and os.minor(st.st_rdev) == 0

def opaque(path):
    try:
        return os.getxattr(path, "user.overlay.opaque") == b"y"
    except OSError:
        return False

def text(path):
    try:
        with open(path, "rb") as f:
            data = f.read(400000)
    except OSError:
        return None
    if b"\0" in data[:8192]:
        return None
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return None

def sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()[:16]

def tilde(p):
    return "~" + p[len(home):] if p == home or p.startswith(home + "/") else p

def prio(real):
    if real.startswith(home + "/.config/hypr/") or real.startswith(home + "/.config/systemd/"):
        return 0  # what changes your desktop
    if not real.startswith(home + "/"):
        return 1  # system files (the root step)
    if "/.local/state/hyprbro/" in real:
        return 3  # HyprBro's own bookkeeping
    return 2

def show(kind, real, body=""):
    counts[kind] = counts.get(kind, 0) + 1
    tag = {"new": "NEW    ", "changed": "CHANGED", "deleted": "DELETE ", "replaced dir": "REPLACE"}[kind]
    out.append((prio(real), real, "%s %s\n%s" % (tag, tilde(real), body)))  # diff bodies verbatim (no ~ games)

for name, lower in roots:
    upper = os.path.join(jail, name, "upper")
    for dirpath, dirnames, filenames in os.walk(upper):
        rel = os.path.relpath(dirpath, upper)
        real_dir = os.path.normpath(os.path.join(lower, rel))
        if rel != "." and opaque(dirpath) and os.path.isdir(real_dir):
            show("replaced dir", real_dir + "/", "  (directory replaced: its old contents are gone)\n")
        for fn in sorted(filenames + [d for d in dirnames if os.path.islink(os.path.join(dirpath, d))]):
            up = os.path.join(dirpath, fn)
            real = os.path.normpath(os.path.join(lower, rel, fn))
            if any(n in "/" + os.path.normpath(os.path.join(rel, fn)) for n in NOISE):
                continue
            st = os.lstat(up)
            if is_whiteout(st):
                show("deleted", real)
                continue
            if stat.S_ISLNK(st.st_mode):
                tgt = os.readlink(up)
                if os.path.islink(real) and os.readlink(real) == tgt:
                    continue
                show("new" if not os.path.lexists(real) else "changed", real, "  symlink -> %s\n" % tgt)
                continue
            if not stat.S_ISREG(st.st_mode):
                continue
            exists = os.path.lexists(real)
            if exists and os.path.isfile(real):
                try:
                    if sha(real) == sha(up):
                        if (os.stat(real).st_mode & 0o7777) != (st.st_mode & 0o7777):
                            show("changed", real, "  mode %o -> %o\n" % (os.stat(real).st_mode & 0o7777, st.st_mode & 0o7777))
                        continue
                except OSError:
                    pass
            t_new, t_old = text(up), (text(real) if exists else "")
            if t_new is None or (exists and t_old is None):
                show("changed" if exists else "new", real, "  binary, %d bytes, sha256 %s\n" % (st.st_size, sha(up)))
                continue
            label_old = real if exists else "/dev/null"
            d = subprocess.run(["diff", "-u", "--label", label_old, "--label", real + " (after)", "-", up],
                               input=t_old, capture_output=True, text=True).stdout
            lines = d.splitlines(True)
            if len(lines) > 400:
                lines = lines[:400] + ["  ... (%d more diff lines; full file in the jail was %d bytes)\n" % (len(lines) - 400, st.st_size)]
            show("changed" if exists else "new", real, "".join("  " + l for l in lines))
cmds = open(os.path.join(jail, "commands")).read().splitlines()
head = ["HyprBro dry run: bro %s" % what, "=" * 78,
        "Files: %d new, %d changed, %d deleted, %d directories replaced" % (counts["new"], counts["changed"], counts["deleted"], counts["replaced dir"]),
        "Commands with outside effects that would run (%d):" % len(cmds)] + ["  " + c for c in cmds] + ["", "-" * 78, ""]
if phase_error:
    head.insert(2, phase_error)
titles = {0: "== Your desktop (Hyprland config, user services)", 1: "== System (the one sudo step)",
          2: "== Other files in your home", 3: "== HyprBro bookkeeping (state, manifests, backups)"}
body, last = [], None
for pr, real, txt in sorted(out, key=lambda e: (e[0], e[1])):
    if pr != last:
        body.append(titles[pr] + "\n")
        last = pr
    body.append(txt)
with open(report, "w") as f:
    f.write("\n".join(head) + "\n".join(body))
    notes = os.path.join(jail, "root-plan")
    if os.path.isfile(notes):
        with open(notes) as details:
            f.write("\n== Root hook plans\n" + details.read())
print("\n".join(head[:-3]))
PY
echo
echo "Plan saved to $report"
exit "$rc"
