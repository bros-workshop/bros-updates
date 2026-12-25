-- A stand-in for the compositor's Lua side: it keeps what hl.config sets, runs timers when told to and collects events.
-- test_tryon.py feeds it one call at a time: a length, then that many bytes of Lua. Two such answers come back, the
-- result and the events.
local store, timers, events = {}, {}, {}
local any = setmetatable({}, { __index = function(t) return t end, __call = function(t) return t end })

local function put(t, prefix)
    for key, value in pairs(t) do
        if type(value) == "table" and not value.colors and #value == 0 and next(value) then put(value, prefix .. key .. ".")
        else store[prefix .. key] = value end
    end
end

-- One desktop at a time. A desktop somebody holds on to is empty once nobody is on it, and one with a name has no number.
local desk
local function on(to)
    if desk then desk.id, desk.name = nil, nil end
    local name = to:match("^name:(.*)")
    desk = name and { name = name } or { id = to:match("^[mr]") and 2 or tonumber(to), name = to }
end
on("1")
where = function() return tostring(desk.id or desk.name) end
sample_rule = nil

hl = setmetatable({
    config = function(t) put(t, "") end,
    -- A key nobody set still has a value.
    get_config = function(key) if store[key] == nil then return "default" end return store[key] end,
    timer = function(run, how)
        local timer = { run = run, once = how.type == "oneshot", on = true }
        function timer:set_enabled(on) self.on = on end
        timers[#timers + 1] = timer
        return timer
    end,
    dispatch = function(what)
        if what.event then events[#events + 1] = "custom>>" .. what.event end
        if rawget(what, "workspace") then on(what.workspace) end
    end,
    dsp = setmetatable({ event = function(text) return { event = text } end, focus = function(to) return to end },
        { __index = function() return any end }),
    get_windows = function()
        return { { pid = 7, title = "BrOS Studio", at = { x = 10, y = 10 }, size = { x = 900, y = 600 }, address = "a",
            monitor = { x = 0, y = 0 }, workspace = desk } }
    end,
    get_active_workspace = function() return desk end,
    window_rule = function(rule) if rule.workspace then sample_rule = rule.workspace end end,
}, { __index = function() return any end })
HyprBro = setmetatable({ status = { bailed = false, plugins = {} }, paths_used = {},
    plugin_path = function() return "module.so" end }, { __index = function() return any end })

function tick()
    for _, timer in ipairs(timers) do
        if timer.on then
            if timer.once then timer.on = false end
            timer.run()
        end
    end
end

local function plain(value)
    if type(value) ~= "table" then return tostring(value) end
    local parts = {}
    for key, inner in pairs(value) do parts[#parts + 1] = tostring(key) .. "=" .. plain(inner) end
    table.sort(parts)
    return "{" .. table.concat(parts, ",") .. "}"
end
function dump()
    local lines = {}
    for key, value in pairs(store) do if value ~= "default" then lines[#lines + 1] = key .. "\t" .. plain(value) end end
    table.sort(lines)
    return table.concat(lines, "\n")
end

while true do
    local size = io.read("n")
    if not size then return end
    io.read(1)
    local run, wrong = load(io.read(size))
    local ok, said = false, wrong
    if run then
        -- The real one would stand still.
        debug.sethook(function() error("runs forever", 0) end, "", 20000000)
        ok, said = pcall(run)
        debug.sethook()
    end
    local answer = ok and (type(said) == "string" and said or "ok") or "error: " .. tostring(said)
    local heard = table.concat(events, "\n")
    events = {}
    io.write(#answer, "\n", answer, #heard, "\n", heard)
    io.flush()
end
