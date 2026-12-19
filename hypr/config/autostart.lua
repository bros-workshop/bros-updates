-- A rollback can restore an older bro before these user files are restored.
-- That bro silently accepts unknown session commands. Check the active release.
hl.on("hyprland.start", function ()
    hl.exec_cmd("dbus-update-activation-environment --systemd --all")
    hl.exec_cmd([[bro="$HOME/.local/bin/bro"
        if test -x "$bro" && root=$("$bro" --root-path 2>/dev/null) &&
           test -n "$root" && test -f "$root/core/session/shell.sh"; then
            exec "$bro" session @shell
        else
            exec noctalia
        fi]])
end)
