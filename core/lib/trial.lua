-- Settings being tried on in BrOS Studio (studio/README.md, "Trying on"), and the sample windows that show them.
--
-- Studio's helper (longboard/lib/longboard/tryon.py) sends this text to the compositor once, with
-- `local who = { token, pid, born }` before it, and then short calls to it. What is tried lives in this table and in
-- the running desktop, never in a file. It ends, and every value is what it was, when
--   the helper says so, or is gone: closed, crashed or killed (looked at five times a second while something is on);
--   anything else sets one of the same values: a save, a Deck, a power level;
--   the Deck changes in one frame (deck-switch.lua says so first);
--   the configuration is read again. That starts a new Lua state from the saved files, without this table.
local T = { token = who.token, saved = {}, worn = {}, round = 0, over = 0 }
local old = rawget(_G, "BrosTrial")
if type(old) == "table" and old.close then old.close() end

local function same(a, b)
    if type(a) ~= "table" or type(b) ~= "table" then return a == b end
    for k, v in pairs(a) do if not same(v, b[k]) then return false end end
    for k in pairs(b) do if a[k] == nil then return false end end
    return true
end

-- Does a table given to hl.config, nested or with dotted keys, name something that is being tried?
local function touches(t, prefix)
    for k, v in pairs(t) do
        local key = prefix .. k
        if T.saved[key] ~= nil or type(v) == "table" and touches(v, key .. ".") then return true end
    end
    return false
end

-- The helper's process: field 22 of its stat is when it started, so a new process with the same number is not it.
-- Its name may hold anything, so the fields are counted from the last bracket.
local function alive()
    local f = io.open("/proc/" .. who.pid .. "/stat")
    if not f then return false end
    local rest = f:read("a"):match(".*%) (.*)")
    f:close()
    local at = 2
    for field in (rest or ""):gmatch("%S+") do
        at = at + 1
        if at == 3 and (field == "Z" or field == "X") then return false end
        if at == 22 then return field == who.born end
    end
    return false
end

local function guard(on)
    if on and not T.real then
        local real = hl.config
        T.real = real
        T.watch = function(given)
            if type(given) == "table" and touches(given, "") then T.off() end
            return real(given)
        end
        hl.config = T.watch
    elseif not on and T.real then
        if hl.config == T.watch then hl.config = T.real end
        T.real, T.watch = nil, nil
    end
end

local function set(values)
    if next(values) then (T.real or hl.config)(values) end
end

-- Every value goes back in one step, so it is one picture on the screen. The helper hears of it when it was not the
-- helper that asked.
function T.off(asked)
    if next(T.saved) == nil and not T.motion then return end
    local saved, motion = T.saved, T.motion
    guard(false)
    T.saved, T.worn, T.motion, T.over = {}, {}, nil, T.round
    set(saved)
    if motion then pcall(motion) end
    if not asked then hl.dispatch(hl.dsp.event("bros-trial-over " .. T.token .. " " .. T.round)) end
end

-- Everything that is worn now: compositor key -> value. A key left out goes back. `motion` puts the window animations
-- back later, for a call that is followed by other animations; false = they go back now. The helper counts its trials:
-- a change that was on its way while something else ended this one must not start it again.
function T.wear(round, values, motion)
    if round <= T.over then error("trial: over", 0) end
    T.round = round
    local change = {}
    for key, value in pairs(values) do
        if T.saved[key] == nil then
            local was = hl.get_config(key)
            if was ~= nil then T.saved[key], change[key] = was, value end
        elseif not same(T.worn[key], value) then
            change[key] = value
        end
    end
    for key, was in pairs(T.saved) do
        if values[key] == nil then change[key], T.saved[key] = was, nil end
    end
    if not motion and T.motion then pcall(T.motion) end
    T.worn, T.motion = values, motion or nil
    guard(next(T.saved) ~= nil or T.motion ~= nil)
    set(change)
end

-- The page's sample windows stay where the page has its opening. `box` is that opening inside Studio's window, and
-- each sample has its own place in it. They are Studio's own windows, so they are gone when Studio is. They never take
-- the keyboard or the pointer: `look_focused` lets the front one look like the window in use all the same.
local function mine(title)
    for _, w in ipairs(hl.get_windows()) do
        if w.pid == T.stage.pid and w.title == title then return w end
    end
end

-- How a call names a desktop. One with a name ("desktop", "gaming") has no number. The text outlives the desktop: an
-- empty one goes as soon as nobody is on it.
local function address(desk)
    if type(desk.id) == "number" and desk.id > 0 then return tostring(desk.id) end
    local name = tostring(desk.name)
    return name:match("^special") and name or "name:" .. name
end

local function put(w, x, y, width, height)
    local window = "address:" .. w.address
    if w.size.x ~= width or w.size.y ~= height then
        hl.dispatch(hl.dsp.window.resize({ window = window, x = width, y = height }))
    end
    if w.at.x ~= x or w.at.y ~= y then hl.dispatch(hl.dsp.window.move({ window = window, x = x, y = y })) end
end

function T.place()
    if not T.stage or T.swooping then return end
    local home = mine(T.stage.title)
    local monitor, desk = home and home.monitor, home and home.workspace
    if not monitor or not desk then return end
    local at = { home.at.x, home.at.y, address(desk) }
    if same(at, T.stage.at) then return end
    T.stage.at = at
    for name, box in pairs(T.stage.samples) do
        local x, y = at[1] + box[1], at[2] + box[2]
        local rule = "bros-sample-" .. name
        hl.window_rule({ name = rule, match = { class = "^org.quickshell$", title = "^" .. box[5] .. "$" },
            float = true, no_initial_focus = true, no_focus = true, no_max_size = true,
            workspace = at[3] .. " silent",
            move = { x - monitor.x, y - monitor.y }, size = { box[3], box[4] } })
        if box[6] then pcall(hl.window_rule, { name = rule, look_focused = true }) end
        local w = mine(box[5])
        if w then put(w, x, y, box[3], box[4]) end
    end
end

function T.show(stage)
    T.stage = stage
    T.place()
end

-- The front sample goes aside and comes back, for what only shows in a move.
function T.swoop()
    local box = T.stage and T.stage.samples.front
    local w = box and mine(box[5])
    if not w or T.swooping then return end
    T.swooping = true
    local x, y = w.at.x, w.at.y
    put(w, x - math.floor(box[1] * 0.8), y - math.floor(box[2] * 0.7), box[3], box[4])
    hl.timer(function()
        T.swooping = nil
        if T.stage then T.stage.at = nil end
        T.place()
    end, { timeout = 650, type = "oneshot" })
end

-- Kickflip only shows when the desktop turns, so the page can ask for one turn: to the desktop beside this one and
-- back. Someone who goes elsewhere meanwhile stays there.
function T.turn()
    local function here()
        local desk = hl.get_active_workspace()
        return desk and address(desk)
    end
    local home = here()
    if T.turning or not home then return end
    local function go(to) hl.dispatch(hl.dsp.focus({ workspace = to })) return here() end
    local away = go("m+1")
    if away == home then away = go("r+1") end
    T.turning = true
    hl.timer(function()
        T.turning = nil
        if away and here() == away then go(home) end
    end, { timeout = 1300, type = "oneshot" })
end

-- The look at the helper, while it has something on the screen.
T.timer = hl.timer(function()
    if not alive() then T.close() else T.place() end
end, { timeout = 200, type = "repeat" })
function T.close()
    T.off()
    T.timer:set_enabled(false)
    if rawget(_G, "BrosTrial") == T then rawset(_G, "BrosTrial", nil) end
end
rawset(_G, "BrosTrial", T)
