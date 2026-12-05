-- Adopted configs may have the original monitor-only actions. Replace them
-- explicitly before the user's local overlay loads.
do
    local registry = HyprShortcuts
    local raw = hl.__shortcuts_raw

    local function replace(entry, dispatcher, description)
        if entry.kb then entry.kb:remove() end
        entry.opts.description = entry.opts.description or entry.opts.desc or description
        entry.dispatcher, entry.is_function, entry.action = dispatcher, true, nil
        entry.kb = not entry.disabled and raw.bind(entry.effective, dispatcher, entry.opts) or nil
    end

    local function install(chord, dispatcher, description)
        hl.unbind(chord)
        local entry = registry and raw and registry.by_id and registry.by_id[chord:lower()]
        if entry then
            local previous = entry.dispatcher
            replace(entry, dispatcher, description)
            for _, alias in ipairs(registry.binds) do
                if alias.added and alias.target == entry.id and alias.dispatcher == previous then
                    replace(alias, dispatcher, description)
                end
            end
        else
            hl.bind(chord, dispatcher, { description = description })
        end
    end

    for _, direction in ipairs({ { "Left", "l", "m-1" }, { "Right", "r", "m+1" } }) do
        local key, dir, workspace = table.unpack(direction)
        local toMonitor = hl.dsp.window.move({ monitor = dir })
        local toWorkspace = hl.dsp.window.move({ workspace = workspace, follow = true })
        for _, workspaceOnly in ipairs({ false, true }) do
            local chord = "SUPER + " .. (workspaceOnly and "CONTROL + " or "") .. "SHIFT + " .. key
            local description = workspaceOnly and "Carry window to the adjacent workspace" or
                "Carry window " .. key:lower() .. " to monitor or workspace"
            local dispatcher = function()
                if not workspaceOnly and hl.get_monitor(dir) then return hl.dispatch(toMonitor) end
                local cube = hl.plugin.kickflip
                if cube and cube.move_window and cube.move_window(dir) then return end
                return hl.dispatch(toWorkspace)
            end

            install(chord, dispatcher, description)
        end
    end

    -- SUPER + SHIFT + 1..3 send a window to monitor N. With that monitor unplugged (or never named in
    -- MONITOR1..3) they send it to workspace N instead of failing. Number-row keys are bound by keycode.
    for n = 1, 3 do
        local chord = "SUPER + SHIFT + code:" .. (9 + n)
        local toWorkspace = hl.dsp.window.move({ workspace = "m~" .. n, follow = true })
        install(chord, function()
            local name = _G["MONITOR" .. n]
            if type(name) == "string" and name ~= "" and hl.get_monitor(name) then
                return hl.dispatch(hl.dsp.window.move({ monitor = name }))
            end
            return hl.dispatch(toWorkspace)
        end, "Send window to monitor " .. n .. ", or workspace " .. n .. " without it")
    end
end
