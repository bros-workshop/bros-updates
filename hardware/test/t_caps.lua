-- A simulated compositor. Load the real shortcut registry and real Caps hook.
do -- test guard: docs/TEST-GUARD.md
    local sandbox = os.getenv("HYPRBRO_TEST_SANDBOX")
    if not sandbox or sandbox == "" then os.exit(3) end
end
local repo, fixture = arg[1], arg[2]
package.path = repo .. "/hypr/?.lua;" .. package.path
local config = { kb_layout = "us,de", kb_options = "compose:ralt", kb_file = "[[EMPTY]]" }
local devices, writes, active, batches, events = {}, 0, {}, 0, {}
local launches = {}
for i = 1, 2 do
    devices[i] = { address = "private-" .. i, type = "keyboard", name = "Same name",
        layout = config.kb_layout, options = config.kb_options, active_layout_index = 1,
        caps_lock = false, num_lock = true }
end
devices[3] = { type = "mouse", address = "unrelated" }
local function device() end
hl = {
    dsp = {}, define_submap = function() end, gesture = function() end, unbind = function() end, device = device,
    on = function(name, fn) events[name] = fn end,
    exec_cmd = function(cmd) launches[#launches + 1] = cmd end,
    get_config = function(key) return config[key:sub(7)] end,
    get_devices = function() return devices end,
    bind = function(key, callback, opts)
        local b = { key = key, ignore_mods = opts and opts.ignore_mods or false }
        function b:remove() active[self] = nil end
        function b:is_enabled() return active[self] end
        active[b] = true
        return b
    end,
    config = function(changes)
        writes = writes + 1
        config.kb_options = changes.input.kb_options
        for _, d in ipairs(devices) do
            if d.type == "keyboard" then
                d.active_layout_index = 0
                if fixture ~= "stuck" then d.options = config.kb_options end
            end
        end
    end,
}
HyprShortcutsPaths = { config_dir = repo .. "/hypr/config", verify = true }
dofile(repo .. "/hypr/config/shortcuts.lua")
local finish = dofile(repo .. "/hypr/config/caps.lua").begin(hl)
if fixture == "symbol" then hl.bind("SHIFT + Caps_Lock", function() end) end
if fixture == "number" then hl.bind("code:66", function() end) end
if fixture == "personal" then config.kb_options = "ctrl:nocaps" end
if fixture == "file" then config.kb_file = "personal.xkb" end
if fixture == "device" then hl.device({ name = "unplugged", kb_options = "caps:escape" }) end
if fixture == "locked" then devices[2].caps_lock = true end
if fixture == "mixed" then devices[2].active_layout_index = 0 end
if fixture == "plain" then
    config.kb_options = "[[EMPTY]]"
    devices[1].options, devices[2].options = "", ""
end
HyprShortcuts.apply_added()
local caps = finish(HyprShortcuts)
assert(hl.device == device)
local function answer(line)
    if line == "load" then
        events["config.reloaded"]()
        events["hyprland.start"]()
        return HyprShortcuts.json(launches)
    end
    if line == "ride" then  -- hl.deck.apply: the files' values again, no new parse
        config.kb_options = fixture == "plain" and "[[EMPTY]]" or "compose:ralt"
        events["config.reloaded"]()
        return "ok"
    end
    if line == "inspect" then
        local binds = {}
        for b in pairs(active) do binds[#binds+1] = { b.key, b.ignore_mods } end
        return HyprShortcuts.json({ writes = writes, options = config.kb_options, binds = binds,
            groups = { devices[1].active_layout_index, devices[2].active_layout_index }, batches = batches })
    end
    if line == "replace" then devices[2].address = "another"; return "ok" end
    if line == "move" then devices[1].active_layout_index = 0; devices[2].active_layout_index = 0; return "ok" end
    if line == "custom" then config.kb_options = "compose:lwin"; return "ok" end
    if line == "j/configerrors" then return '[""]' end  -- what hyprctl answers when all is well
    if line == "[[BATCH]]switchxkblayout all 0;switchxkblayout all 1" then
        batches = batches + 1
        devices[1].active_layout_index, devices[2].active_layout_index = 1, 1
        return "ok"
    end
    if line == '/repl return HyprBroCaps("status")' then return caps("status") end
    local id, choice = line:match('^/repl return HyprBroCaps%("prepare","(%x+)","(%a+)"%)$')
    if id then return caps("prepare", id, choice) end
    return caps("apply", assert(line:match('^/repl return HyprBroCaps%("apply","(%x+)"%)$'), line))
end
for line in io.lines() do
    print(answer(line))
    io.flush()
end
