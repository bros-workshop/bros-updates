hl.window_rule({ match = { class = "^org\\.bros\\.Pad$" }, float = true, center = true, opacity = "1.0 override" })
if rawget(_G, "HyprShortcuts") and HyprShortcuts.replaces_slots then
    hl.bind("ALT + N", hl.dsp.exec_cmd('"$HOME/.local/bin/bro" pad'),
        { action = "pad.open", since = 2, description = "Open Pad" })
end
