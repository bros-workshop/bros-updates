-- The key is this one line. Alt opens an app by its first letter.
if rawget(_G, "HyprShortcuts") and HyprShortcuts.replaces_slots then
    hl.bind("ALT + P", hl.dsp.exec_cmd('"$HOME/.local/bin/bro" phone'),
        { action = "phone.open", since = 2, description = "Open Phone" })
end
