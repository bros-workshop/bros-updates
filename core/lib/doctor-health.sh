# shellcheck shell=bash
# Read-only probes. Report through bro doctor's add STATUS NAME MESSAGE.

doctor_proc_env() {
    grep -zm1 "^$2=" "/proc/$1/environ" 2>/dev/null | tr -d '\000'
}

doctor_bro_path() {
    local label="$1" search="$2" resolved
    resolved=$(PATH="$search" type -P bro)
    if [ -n "$resolved" ] && [ "$resolved" -ef "$HOME/.local/bin/bro" ]; then
        add 0 session-path "$label can find the installed bro."
    elif [ -n "$resolved" ]; then
        add 1 session-path "$label finds a different bro first. Check your PATH order or use ~/.local/bin/bro."
    else
        add 1 session-path "$label cannot find bro. Use ~/.local/bin/bro and sign out and back in to load the updated session PATH."
    fi
}

doctor_qt() {
    local shell_bin="$1" version detail runtime built rc=0
    version=$(LC_ALL=C bro_timeout 15 "$shell_bin" --version -vv --no-color 2>&1) || rc=$?
    if [ "$rc" = 124 ] || [ "$rc" = 137 ]; then  # out of time: a PC that is still busy after an update isn't broken
        add 1 qt "The program that draws BrOS windows is slow to answer right now. Ask me again in a minute."
        return
    elif [ "$rc" != 0 ]; then
        add 2 qt "The program that draws BrOS windows could not report its version. Check qs --version -vv and update qs and Qt together."
        return
    fi
    detail=$(sed -nE 's/^Qt: +([0-9.]+) +\(built against ([0-9.]+)\).*$/\1 \2/p' <<<"$version")
    if [ -n "$detail" ]; then
        read -r runtime built <<<"$detail"
    else
        runtime=$(sed -nE 's/^ *Runtime Qt [Vv]ersion: *([0-9.]+).*$/\1/p' <<<"$version")
        built=$(sed -nE 's/^ *Buildtime Qt [Vv]ersion: *([0-9.]+).*$/\1/p' <<<"$version")
    fi
    if [ -z "$built" ] || [ -z "$runtime" ]; then
        add 1 qt "The program that draws BrOS windows does not report both Qt versions. Run qs --version -vv to see its build information."
    elif [ "$runtime" = "$built" ]; then
        add 0 qt "The program that draws BrOS windows was built against the active Qt $runtime."
    else
        add 1 qt "The program that draws BrOS windows was built against Qt $built and is loading Qt $runtime. Use a signed quickshell package built against the installed Qt release."
    fi
}

doctor_session() {
    local sig rt pid compositor manager daemon_pid search uwsm=0 launcher_path="$PATH" qs
    if [ -f "$HOME/.local/bin/bro" ] && [ -x "$HOME/.local/bin/bro" ]; then
        add 0 executable "Installed launcher ~/.local/bin/bro is executable."
        doctor_bro_path "The calling shell" "$PATH"
    elif bro_installed core || [ -e "$HOME/.local/bin/bro" ] || [ -L "$HOME/.local/bin/bro" ]; then
        add 2 executable "Installed launcher ~/.local/bin/bro is missing or unusable. Run bro install from your BrOS checkout."
    fi

    if bro_live_ok; then
        sig=${HYPRBRO_HYPR_SIG:-$(bro_hypr_sig)}
        rt="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}"
        if [[ -n "$sig" && "$sig" != */* ]] && read -r pid 2>/dev/null <"$rt/hypr/$sig/hyprland.lock" &&
                [[ "$pid" =~ ^[1-9][0-9]*$ ]] && [ "$(cat "/proc/$pid/comm" 2>/dev/null)" = Hyprland ]; then
            compositor=$(doctor_proc_env "$pid" PATH)
            if [ -n "$compositor" ]; then
                doctor_bro_path "Hyprland at startup" "${compositor#PATH=}"
                launcher_path=${compositor#PATH=}
            else
                add 1 session-path "Hyprland's startup PATH could not be read."
            fi

            if grep -q '/wayland-wm@' "/proc/$pid/cgroup" 2>/dev/null ||
                    [ -n "$(doctor_proc_env "$pid" UWSM_WAIT_VARNAMES)" ] ||
                    [[ $(doctor_proc_env "$pid" DESKTOP_SESSION) == *uwsm* ]]; then
                uwsm=1
                if [ -n "$compositor" ] && ! PATH="$launcher_path" type -P uwsm >/dev/null; then
                    add 2 shortcuts "Hyprland cannot find uwsm for app shortcuts. Reinstall uwsm and sign out and back in."
                fi
            fi
            manager=$(bro_timeout 3 systemctl --user show-environment 2>/dev/null | sed -n '/^PATH=/{p;q;}')
            if [ -n "$manager" ]; then
                doctor_bro_path "The systemd user manager" "${manager#PATH=}"
                [ "$uwsm" = 0 ] || launcher_path=${manager#PATH=}
            elif [ "$uwsm" = 1 ]; then
                add 1 session-path "The systemd user manager's PATH could not be read."
            fi
            if [ "$uwsm" = 1 ]; then
                daemon_pid=$(bro_timeout 3 systemctl --user show -p MainPID --value wayland-wm-app-daemon.service 2>/dev/null)
                if [[ "$daemon_pid" =~ ^[1-9][0-9]*$ ]]; then
                    search=$(doctor_proc_env "$daemon_pid" PATH)
                    if [ -n "$search" ]; then
                        doctor_bro_path "The UWSM app daemon" "${search#PATH=}"
                    else
                        add 1 session-path "The running UWSM app daemon's PATH could not be read."
                    fi
                fi
            fi
        else
            add 0 session-path "No running Hyprland session found. Startup PATH and shortcut checks are available after sign-in."
        fi
    fi

    qs=""
    if bro_installed studio || bro_installed welcome; then
        qs=$(PATH="$launcher_path" type -P qs)
        if [ -n "$qs" ]; then
            doctor_qt "$qs"
        else
            add 2 qt "The application launcher cannot find qs, which draws BrOS windows. Install the compatible quickshell package."
        fi
    fi
    if bro_installed studio; then
        if [ -f "$HOME/.local/bin/bro" ] && [ -x "$HOME/.local/bin/bro" ] &&
                [ -x "$HYPRBRO_ROOT/studio/bin/bro-studio" ] &&
                [ -x "$HYPRBRO_ROOT/studio/bin/bro-toggles" ] &&
                [ -x "$HYPRBRO_ROOT/studio/bin/bro-hardware" ] && [ -n "$qs" ]; then
            add 0 shortcuts "Studio, Toggles and Hardware have their launchers and qs, which draws them."
        else
            add 2 shortcuts "A settings launcher, or qs, which draws the windows, is missing. Run ~/.local/bin/bro install --only studio once bro is available."
        fi
    fi
}

doctor_secure_boot() {
    local root="$1" fw lock sig state expected=0
    if [ ! -d "$root/sys/firmware/efi" ]; then
        add 0 secure-boot "UEFI Secure Boot state is unavailable outside a UEFI boot."
        return
    fi
    fw=$(od -An -j4 -N1 -tu1 "$root/sys/firmware/efi/efivars/SecureBoot-8be4df61-93ca-11d2-aa0d-00e098032b8c" 2>/dev/null)
    if grep -q '^ENABLE_VERIFICATION=yes$' "$root/etc/default/limine" 2>/dev/null; then expected=1; fi
    case "${fw//[[:space:]]/}" in
        0)
            if [ "$expected" = 1 ]; then
                add 1 secure-boot "Secure Boot is off. This BrOS installation was configured for signed boot. Check Secure Boot in firmware."
            else
                add 0 secure-boot "Secure Boot is off."
            fi
            return ;;
        1) ;;
        *) add 1 secure-boot "Secure Boot state could not be read from firmware."; return ;;
    esac
    lock=$(cat "$root/sys/kernel/security/lockdown" 2>/dev/null)
    sig=$(cat "$root/sys/module/module/parameters/sig_enforce" 2>/dev/null)
    case "$lock" in
        *"[integrity]"*) state=integrity ;;
        *"[confidentiality]"*) state=confidentiality ;;
        *"[none]"*) state=off ;;
        *) state=unknown ;;
    esac
    case "$sig" in Y) sig=enforced ;; N) sig=off ;; *) sig=unknown ;; esac
    if [[ "$state" = integrity || "$state" = confidentiality ]] && [ "$sig" = enforced ]; then
        add 0 secure-boot "Secure Boot is on. Kernel lockdown: $state. Module signatures: $sig."
    else
        add 1 secure-boot "Secure Boot is on. Kernel lockdown: $state. Module signatures: $sig. Check the running boot entry and BrOS signing setup."
    fi
}

doctor_encryption() {
    local root="$1" device chain type fstype version mapped=0
    device=$(findmnt -nv -o SOURCE --mountpoint / 2>/dev/null)
    if [[ "$device" == /dev/* ]] && chain=$(lsblk -snro TYPE,FSTYPE,FSVER -- "$device" 2>/dev/null) && [ -n "$chain" ]; then
        while read -r type fstype version; do
            if [ "$type" = crypt ]; then mapped=1; fi
            if [ "$fstype" = crypto_LUKS ] && [ "$mapped" = 1 ]; then
                case "$version" in 1|2) version="LUKS$version" ;; *) version=LUKS ;; esac
                add 0 encryption "The mounted system drive uses $version encryption."
                return
            fi
        done <<<"$chain"
        if [ "$mapped" = 1 ]; then
            add 0 encryption "The system drive has an active encrypted mapping. LUKS version could not be verified."
            return
        fi
    fi
    if grep -Eq '(^|[[:space:]])rd\.luks\.name=[^[:space:]]+=bros-root([[:space:]]|$)' "$root/proc/cmdline" 2>/dev/null; then
        add 1 encryption "Boot requests an encrypted BrOS system drive but Doctor could not confirm its active mapping."
    elif [ -n "${chain:-}" ]; then
        add 0 encryption "No LUKS or dm-crypt mapping found for the mounted system drive."
    else
        add 0 encryption "The mounted system drive could not be traced to a block device."
    fi
}
