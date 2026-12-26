-- One all-keyboard preference. Loaded around the configuration so a personal
-- device rule wins even if the keyboard to which it applies is unplugged.
local caps = {}

local function owns_caps(entry)
    if entry.disabled then return false end
    local keys = entry.effective:lower():gsub("%s+", "")
    for key in keys:gmatch("[^+,]+") do
        if key == "caps_lock" or key == "capslock" or key == "caps" or key == "0xffe5"
            or key == "66" or key:match("^code:0*66$") or key:match("^raw:0*66$")
            or key:match("^code:0x0*42$") then return true end
    end
    return false
end

local function clean(s)
    if s == "[[EMPTY]]" then return "" end
    return s
end

-- Resolve the active release when Hyprland did not inherit a root. No
-- resident process and no settings database created just by starting up.
local function on_load(hl, restore)
    if os.getenv("HYPRBRO_NO_LIVE") == "1" then return end
    local started = false
    local function sync()
        if started then return end
        started = true
        hl.exec_cmd('test -f "${HYPRBRO_STATE:-${XDG_STATE_HOME:-$HOME/.local/state}/hyprbro}/controls/buttons.sqlite"'
            .. ' && HYPRBRO_ROOT=${HYPRBRO_ROOT:-$("$HOME/.local/bin/bro" --root-path)}'
            .. ' && [ -n "$HYPRBRO_ROOT" ] && exec python3 -IB "$HYPRBRO_ROOT/core/lib/run.py" "$HYPRBRO_ROOT/hardware/lib/caps.py" --sync')
    end
    hl.on("config.reloaded", function()
        -- A Deck ride on Halfpipe reads the values again without a new parse.
        if not restore() then sync() end
    end)
    hl.on("hyprland.start", sync)
end

function caps.begin(hl)
    local device, scoped = hl.device, false
    local function watch(d, ...)
        if type(d) ~= "table" or d.kb_file or d.kb_layout or d.kb_options or d.kb_rules
            or d.kb_variant or d.kb_model then scoped = true end
        return device(d, ...)
    end
    if device then hl.device = watch end

    return function(registry)
        local intact = device and hl.device == watch
        if intact then hl.device = device end
        if not registry or not registry.json then return end
        local original = clean(hl.get_config("input.kb_options"))
        local layout = clean(hl.get_config("input.kb_layout"))
        local mode, binding, pending = "default", nil, nil
        local generation = tostring(watch) .. ":" .. tostring(os.clock())

        local function options(choice)
            if choice == "default" then return original end
            local opt = choice == "escape" and "caps:escape" or "caps:none"
            return original == "" and opt or original .. "," .. opt
        end

        local function snapshot()
            if not intact or scoped then return { error = "device" } end
            if not registry.added_applied or #registry.load_errors > 0
                or not hl.__shortcuts_raw or not hl.__shortcuts_raw.bind then return { error = "registry" } end
            for _, entry in ipairs(registry.binds) do
                if owns_caps(entry) then return { error = "shortcut" } end
            end
            local file = clean(hl.get_config("input.kb_file"))
            if (file and file ~= "") or type(original) ~= "string" or original:lower():find("caps", 1, true)
                then return { error = "personal" } end
            if clean(hl.get_config("input.kb_options")) ~= options(mode)
                or clean(hl.get_config("input.kb_layout")) ~= layout then return { error = "external" } end
            if mode == "off" and not (binding and binding:is_enabled())
                or mode ~= "off" and binding then return { error = "binding" } end

            local keyboards = {}
            for _, d in ipairs(hl.get_devices()) do
                if d.type == "keyboard" then
                    local id = tostring(d.address)
                    if not d.address or keyboards[id] or d.layout ~= layout or type(layout) ~= "string"
                        or type(d.active_layout_index) ~= "number" or type(d.caps_lock) ~= "boolean"
                        then return { error = "keyboard" } end
                    if clean(d.options or "") ~= options(mode) then return { error = "busy" } end
                    keyboards[id] = { layout = layout, group = d.active_layout_index, locked = d.caps_lock,
                        num = d.num_lock, model = d.model, rules = d.rules, variant = d.variant }
                end
            end
            if not next(keyboards) then return { error = "empty" } end
            return { generation = generation, mode = mode, options = options(mode), devices = keyboards }
        end

        local function change(choice)
            if mode == choice then return "selected" end
            -- caps:none alone leaks a physical key event. Only Off needs a
            -- consuming bind. Escape stays a native XKB key, including Shift.
            if choice == "off" then
                binding = hl.__shortcuts_raw.bind("code:66", function() end, { ignore_mods = true })
                if not binding then return "binding" end
                if not binding:is_enabled() then
                    binding:remove()
                    binding = nil
                    return "binding"
                end
            end
            local ok = pcall(hl.config, { input = { kb_options = options(choice) } })
            if binding and (mode == "off" and ok or choice == "off" and not ok) then
                binding:remove()
                binding = nil
            end
            if not ok then return "unverified" end
            mode = choice
            return "selected"
        end

        on_load(hl, function()
            return mode ~= "default" and clean(hl.get_config("input.kb_options")) == original
                and pcall(hl.config, { input = { kb_options = options(mode) } })
        end)
        return function(op, id, choice)
            if op == "status" then return registry.json(snapshot()) end
            local ticket = pending
            pending = nil
            if type(id) ~= "string" or #id ~= 32 or not id:match("^[0-9a-f]+$") then return "invalid" end
            local now = snapshot()
            if now.error then return now.error end
            local group
            for _, d in pairs(now.devices) do
                if d.locked then return "locked" end
                if group and group ~= d.group then return "mixed" end
                group = d.group
            end
            local state = registry.json(now)
            if op == "prepare" then
                if choice ~= "default" and choice ~= "escape" and choice ~= "off" then return "invalid" end
                pending = { id = id, state = state, choice = choice }
                return state
            end
            if op ~= "apply" or not ticket or ticket.id ~= id or ticket.state ~= state then return "stale" end
            return change(ticket.choice)
        end
    end
end

return caps
