-- Auto-start. Under UWSM, prefer XDG autostart (https://wiki.archlinux.org/title/XDG_Autostart);
-- components start their own services. The shell (bar, launcher, notifications) is Noctalia.
hl.on("hyprland.start", function ()
    hl.exec_cmd("dbus-update-activation-environment --systemd --all")
    hl.exec_cmd("noctalia")
end)
