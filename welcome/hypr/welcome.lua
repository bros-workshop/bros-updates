-- HyprBro Welcome (the first-run guide). Installed by welcome/hooks/install as ~/.config/hypr/hyprbro/95-welcome.lua;
-- core's loader skips it while bailed (so Welcome never starts on a bailed session). Don't edit: reinstall instead.
local bro = [[@BRO@]]   -- replaced at install time: ~/.local/bin/bro (the release, never a checkout)

-- Welcome draws one overlay layer over the desktop: blur what's behind its glass card, nothing else (the input mask
-- leaves the rest of the desktop clickable), no layer animation (Welcome animates itself).
hl.layer_rule({ name = "bro-welcome", match = { namespace = "^bro-welcome$" }, blur = true, ignore_alpha = 0.02, no_anim = true })

-- Welcome reserves the left column for its coach. Keep a 12 px gutter around the two real
-- toplevels so compositor opacity, frost, borders and window effects still apply independently.
local coach = "min(660,max(540,monitor_w*0.36))"
local pane = { "monitor_w-36-" .. coach, "monitor_h*0.425-6" }
hl.window_rule({ name = "bro-welcome-sample-a", match = { title = "^(bro-welcome-sample-a)$" }, float = true,
    size = pane, move = { coach .. "+24", "monitor_h*0.06" } })
hl.window_rule({ name = "bro-welcome-sample-b", match = { title = "^(bro-welcome-sample-b)$" }, float = true,
    size = pane, move = { coach .. "+24", "monitor_h*0.485+6" }, no_initial_focus = true })
-- Moves needs one unobstructed practice window above its instruction strip.
hl.window_rule({ name = "bro-welcome-sample-lesson", match = { title = "^(bro-welcome-sample-lesson)$" }, float = true,
    size = { "monitor_w-24", "monitor_h*0.54-36" }, move = { 12, "monitor_h*0.06" } })

-- The first login opens Welcome once. `--first-login` exits at once unless this machine was set up fresh and Welcome
-- has never opened (it never nags; `bro welcome` any time).
hl.on("hyprland.start", function()
    -- Leave the desktop accessible during crash recovery. A later healthy
    -- start can still open the tour because no Welcome state was written.
    local guard = HyprBro and HyprBro.status and HyprBro.status.guard
    if guard and guard.decision ~= "ok" then return end
    -- Most logins come after the tour. Read that here instead of starting Python for the same answer (state.py).
    local paths = HyprBro and HyprBro.paths_used
    local file = paths and io.open(paths.state .. "/welcome/state.json")
    local text = file and file:read("a") or ""
    if file then file:close() end
    if text:find('"auto_opened": "', 1, true) and text:find('"show_again": false', 1, true) then return end
    hl.exec_cmd(bro .. " welcome --first-login")
end)
