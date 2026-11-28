-- lingo (HyprBro component): the HyprBro terminal. Installed by lingo/hooks/install as
-- ~/.config/hypr/hyprbro/70-lingo.lua; core's loader skips it while bailed (then SUPER + Return is your plain
-- terminal again, from the base config). Don't edit: re-run the install.
local term = [==[@TERMCMD@]==]   -- the HyprBro terminal, started directly (kitty, single instance): no shell or python on the key path

-- uwsm sessions start apps as systemd units, like the base config's own terminal key
local prefix = (rawget(_G, "HyprShortcuts") and HyprShortcuts.launch_prefix)
    or ((os.getenv("UWSM_WAIT_VARNAMES") and "uwsm app -- ") or "")
local plain = rawget(_G, "TERMINAL") or "kitty"

-- SUPER + Return becomes the HyprBro terminal. If the Shortcuts overlay (SUPER + /) recorded the base bind, swap
-- its action in place: the overlay keeps ONE entry and a remap you made there keeps working. Otherwise unbind +
-- bind. Either way the base config is untouched: uninstall or bail and the plain terminal is back on this key.
local function take_over(keys, dispatcher, opts)
    local S = rawget(_G, "HyprShortcuts")
    local ok = pcall(function()
        local e = S and S.by_id and S.by_id[S.normalize(keys):lower()]
        if not e or e.disabled then error("not recorded") end
        if e.kb then e.kb:remove() end
        local raw = (hl.__shortcuts_raw and hl.__shortcuts_raw.bind) or hl.bind
        local kb = raw(e.effective or keys, dispatcher, opts)
        if not kb then error("bind failed") end
        e.kb, e.dispatcher, e.opts, e.action, e.is_function = kb, dispatcher, opts, nil, false
        e.source, e.line = "hyprbro/70-lingo.lua", 0
    end)
    if not ok then
        hl.unbind(keys)
        hl.bind(keys, dispatcher, opts)
    end
end
take_over("SUPER + Return", hl.dsp.exec_cmd(prefix .. term), { description = "HyprBro terminal (bro term)" })

-- SUPER + ALT + Return: the plain terminal, always one chord away
hl.bind("SUPER + ALT + Return", hl.dsp.exec_cmd(prefix .. plain), { description = "Plain terminal" })

-- crisp text on smoked glass: the window itself stays opaque; kitty draws the translucent background and
-- Hyprland's blur shows through it
hl.window_rule({ match = { class = "^hyprbro-term$" }, opacity = "1.0 override" })
-- `bro term --palette`: a small floating move palette
hl.window_rule({ match = { class = "^hyprbro-palette$" }, float = true, center = true, opacity = "1.0 override",
                 size = { "min(monitor_w*0.7, 1100)", "min(monitor_h*0.5, 460)" } })
