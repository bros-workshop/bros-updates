-- lingo (HyprBro component): the HyprBro terminal. Installed by lingo/hooks/install as
-- ~/.config/hypr/hyprbro/70-lingo.lua; core's loader skips it while bailed (then SUPER + Return is your plain
-- terminal again, from the base config). Don't edit: re-run the install.
local term = [==[@TERMCMD@]==]   -- the HyprBro terminal, started directly (kitty, single instance): no shell or python on the key path

-- uwsm sessions start apps as systemd units, like the base config's own terminal key
local prefix = (rawget(_G, "HyprShortcuts") and HyprShortcuts.launch_prefix)
    or ((os.getenv("UWSM_WAIT_VARNAMES") and "uwsm app -- ") or "")
local plain = rawget(_G, "TERMINAL") or "kitty"

-- SUPER + Return becomes the HyprBro terminal: the same action (apps.terminal) bound again, which the shortcut
-- registry treats as the new way to do it. The Shortcuts overlay (SUPER + /) keeps ONE row and a remap you made
-- there keeps working. The base config is untouched: uninstall or bail and the plain terminal is back on this key.
-- (An adopted config keeps its own, older registry, which cannot replace by slot: there the key is unbound first.)
if not (rawget(_G, "HyprShortcuts") and HyprShortcuts.replaces_slots) then hl.unbind("SUPER + Return") end
hl.bind("SUPER + Return", hl.dsp.exec_cmd(prefix .. term),
    { description = "HyprBro terminal (bro term)", action = "apps.terminal" })

-- SUPER + ALT + Return: the plain terminal, always one chord away
hl.bind("SUPER + ALT + Return", hl.dsp.exec_cmd(prefix .. plain), { description = "Plain terminal", action = "apps.terminal_plain" })

-- crisp text on smoked glass: the window itself stays opaque; kitty draws the translucent background and
-- Hyprland's blur shows through it
hl.window_rule({ match = { class = "^hyprbro-term$" }, opacity = "1.0 override" })
-- `bro term --palette`: a small floating move palette
hl.window_rule({ match = { class = "^hyprbro-palette$" }, float = true, center = true, opacity = "1.0 override",
                 size = { "min(monitor_w*0.7, 1100)", "min(monitor_h*0.5, 460)" } })
