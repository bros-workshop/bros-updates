-- HyprBro Welcome (the first-run guide). Installed by welcome/hooks/install as ~/.config/hypr/hyprbro/95-welcome.lua;
-- core's loader skips it while bailed (so Welcome never starts on a bailed session). Don't edit: reinstall instead.
local bro = [[@BRO@]]   -- replaced at install time: ~/.local/bin/bro (the release, never a checkout)

-- Welcome draws one overlay layer over the desktop: blur what's behind its glass card, nothing else (the input mask
-- leaves the rest of the desktop clickable), no layer animation (Welcome animates itself).
hl.layer_rule({ name = "bro-welcome", match = { namespace = "^bro-welcome$" }, blur = true, ignore_alpha = 0.02, no_anim = true })

-- The sample windows of the glass / borders / motion / effects chapters and the moves tutorial: real windows, so
-- every look and effect applies to them; floated to the right of the coach card.
hl.window_rule({ name = "bro-welcome-sample-a", match = { title = "^(bro-welcome-sample-a)$" }, float = true,
    size = { "monitor_w*0.27", "monitor_h*0.40" }, move = { "monitor_w*0.47", "monitor_h*0.12" } })
hl.window_rule({ name = "bro-welcome-sample-b", match = { title = "^(bro-welcome-sample-b)$" }, float = true,
    size = { "monitor_w*0.25", "monitor_h*0.36" }, move = { "monitor_w*0.66", "monitor_h*0.44" }, no_initial_focus = true })

-- The first login opens Welcome once. `--first-login` exits at once unless this machine was set up fresh and Welcome
-- has never opened (it never nags; `bro welcome` any time).
hl.on("hyprland.start", function()
    hl.exec_cmd(bro .. " welcome --first-login")
end)
