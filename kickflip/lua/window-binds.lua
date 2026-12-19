-- Kickflip's versions of the base config's carry keys. Each bind names the same action as the base bind
-- (window.carry.left, window.carry_workspace.right, window.to_monitor.1 ...), so the shortcut registry replaces that
-- entry: one row in the Shortcuts overlay, one live bind, and a remap or "turn off" made there carries over to these.
-- No registry poking: binding the action again is the whole take-over. The one exception is an adopted
-- configuration: it keeps its own, older registry (core/hooks/install does not replace config/ then), which cannot
-- replace by slot, so there the key is unbound first, as before. (A config adopted from elsewhere also has its own
-- binds on these keys with no action names; a current registry gives Kickflip's keys the win over those.)
do
    local function install(action, chord, dispatcher, description)
        if not (rawget(_G, "HyprShortcuts") and HyprShortcuts.replaces_slots) then hl.unbind(chord) end
        hl.bind(chord, dispatcher, { description = description, action = action })
    end

    for _, direction in ipairs({ { "Left", "l", "m-1" }, { "Right", "r", "m+1" } }) do
        local key, dir, workspace = table.unpack(direction)
        local toMonitor = hl.dsp.window.move({ monitor = dir })
        local toWorkspace = hl.dsp.window.move({ workspace = workspace, follow = true })
        for _, workspaceOnly in ipairs({ false, true }) do
            local chord = "SUPER + " .. (workspaceOnly and "CONTROL + " or "") .. "SHIFT + " .. key
            local action = (workspaceOnly and "window.carry_workspace." or "window.carry.") .. key:lower()
            local description = workspaceOnly and "Carry window to the adjacent workspace" or
                "Carry window " .. key:lower() .. " to monitor or workspace"
            local dispatcher = function()
                if not workspaceOnly and hl.get_monitor(dir) then return hl.dispatch(toMonitor) end
                local cube = hl.plugin.kickflip
                if cube and cube.move_window and cube.move_window(dir) then return end
                return hl.dispatch(toWorkspace)
            end

            install(action, chord, dispatcher, description)
        end
    end

    -- SUPER + SHIFT + 1..3 send a window to monitor N. With that monitor unplugged (or never named in
    -- MONITOR1..3) they send it to workspace N instead of failing. Number-row keys are bound by keycode.
    for n = 1, 3 do
        local chord = "SUPER + SHIFT + code:" .. (9 + n)
        local toWorkspace = hl.dsp.window.move({ workspace = "m~" .. n, follow = true })
        install("window.to_monitor." .. n, chord, function()
            local name = _G["MONITOR" .. n]
            if type(name) == "string" and name ~= "" and hl.get_monitor(name) then
                return hl.dispatch(hl.dsp.window.move({ monitor = name }))
            end
            return hl.dispatch(toWorkspace)
        end, "Send window to monitor " .. n .. ", or workspace " .. n .. " without it")
    end
end
