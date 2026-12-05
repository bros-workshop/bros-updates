-- HyprBro Bouncer (lock screen). Installed by bouncer/hooks/install as ~/.config/hypr/hyprbro/60-bouncer.lua;
-- core's loader skips it while bailed. Edit the deck (bouncer.*), not this file.
local bro = [[@BRO@]]          -- replaced at install time: ~/.local/bin/bro (the release, never a checkout)
local bouncer = [[@BOUNCER@]]  -- replaced at install time (absolute path of the bouncer binary)

-- If the lock client ever crashes the session stays locked; this lets Bouncer's supervisor bring a fresh
-- lock client into that still-locked session instead of leaving Hyprland's "lockscreen died" screen up.
hl.config({ misc = { allow_session_lock_restore = true } })

-- The unlock reveal is drawn on an overlay layer surface ("hyprbro-bouncer"): it must appear instantly.
hl.layer_rule({ name = "hyprbro-bouncer", match = { namespace = "^hyprbro-bouncer$" }, no_anim = true })

-- SUPER + L: lock with Bouncer (replaces the Noctalia lock bind from binds.lua).
hl.unbind("SUPER + L")
hl.bind("SUPER + L", hl.dsp.exec_cmd("HYPRBRO_DESKTOP_NOTICE=1 " .. bro .. " lock"))

-- `bro lock preview` (and the one HyprBro Customize opens when you pick a lock screen option) floats in the
-- middle of the screen instead of tiling into your layout.
hl.window_rule({ name = "bouncer-preview", match = { class = "^(hyprbro-bouncer-preview)$" }, float = true, center = true,
    size = { "monitor_w*0.6", "monitor_h*0.6" } })

-- logind watcher: `loginctl lock-session`, lid/idle "lock", and lock-before-sleep. Single instance (flock),
-- asleep in poll() when idle. Started once per Hyprland session.
hl.on("hyprland.start", function()
    hl.exec_cmd("systemctl --user start --no-block hyprbro-bouncer-watch.service || " .. bouncer .. " watch")
end)
