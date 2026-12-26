-- Speak Easy: hold the key and talk, let go and the words are in the box.
hl.layer_rule({
    name = "hyprbro-speakeasy", match = { namespace = "^bro-speakeasy$" },
    no_anim = true, blur = true, ignore_alpha = 0.3,
})
if not (rawget(_G, "HyprShortcuts") and HyprShortcuts.replaces_slots) then return end
local runtime = os.getenv("XDG_RUNTIME_DIR")
if not runtime then return end
hl.config({ decoration = { blur = { input_methods = true, input_methods_ignorealpha = 0.3 } } })

local ACTION = "speakeasy.talk"
local raw = hl.__shortcuts_raw
local key, sign = runtime .. "/bro-speakeasy-key", runtime .. "/bro-speakeasy-escape"
local pressed, releases, escape = false, {}, nil

local function mark(state)
    local file = io.open(key .. ".next", "w")
    if file then file:write(state); file:close(); os.rename(key .. ".next", key) end
end
local function up()
    if pressed then pressed = false; mark("up") end
end
-- The program leaves its number here while its sign is up. A crash can leave the file, never the program.
local function listening()
    local file = io.open(sign)
    local id = file and file:read("n")
    if file then file:close() end
    local name = id and io.open(("/proc/%d/comm"):format(id))
    local alive = name and name:read("l") == "speakeasy"
    if name then name:close() end
    return alive
end
local function toss()
    pressed = false
    escape:set_enabled(false)
    mark("cancel")
end
-- The letting go follows the key, wherever somebody moved it.
local function follow_keys()
    local keys = {}
    for _, bind in ipairs(HyprShortcuts.binds or {}) do
        if bind.kb and (bind.id == ACTION or bind.alias_of == ACTION) and bind.effective then keys[bind.effective] = true end
    end
    for held, bind in pairs(releases) do
        if not keys[held] then bind:remove(); releases[held] = nil end
    end
    for held in pairs(keys) do
        releases[held] = releases[held] or raw.bind(held, up, { release = true, locked = true })
    end
end
local function down()
    follow_keys()
    if not next(releases) then return end -- without a key-up, the microphone would stay on
    pressed = true
    mark("down")
    escape:set_enabled(true)
    -- The sign names the key this desktop really has: "SUPER + E" is Super+E there.
    local name = next(releases):gsub("%s", ""):gsub("%u%u+", function(word) return word:sub(1, 1) .. word:sub(2):lower() end)
    hl.dispatch(hl.dsp.exec_cmd('"$HOME/.local/lib/hyprbro/speakeasy/speakeasy" "' .. name:gsub("[^%w+_]", "") .. '"'))
end

escape = raw.bind("Escape", function()
    if listening() then return toss() end
    escape:set_enabled(false)
    hl.dispatch(hl.dsp.send_shortcut({ mods = "", key = "Escape" }))
end)
escape:set_enabled(false)
-- The program calls this on its way out, so Escape is the app's again.
function BroSpeakEasyGone()
    if not pressed then escape:set_enabled(false) end
end

mark("up")
hl.bind("SUPER + E", down, { action = ACTION, since = 2, description = "Hold and talk to type" })
-- With Super still down, Escape would start the force-quit picker.
local picker = HyprShortcuts.by_id["window.kill_picker"]
if picker and picker.kb and picker.effective == "SUPER + Escape" then
    local original = picker.dispatcher
    hl.bind("SUPER + Escape", function()
        if listening() then return toss() end
        if type(original) == "function" then return original() end
        hl.dispatch(original)
    end, { action = "window.kill_picker" })
end
