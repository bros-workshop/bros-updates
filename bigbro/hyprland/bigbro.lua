hl.layer_rule({
    name = "hyprbro-bigbro", match = { namespace = "^bro-bigbro$" },
    no_anim = true, blur = true, ignore_alpha = 0.15,
})
-- Both shortcut editions. The service creates this marker only while enabled.
-- A non-consuming binding leaves Escape available to the focused application.
local runtime = os.getenv("XDG_RUNTIME_DIR")
if runtime then
    local bind = hl.__shortcuts_raw and hl.__shortcuts_raw.bind or hl.bind
    bind("Escape", function()
        local marker = io.open(runtime .. "/bro-t3-escape", "r+")
        if marker then marker:write("stop"); marker:close() end
    end, { non_consuming = true })
end

-- Keep the edition and the user's remap. Only the original chord has a paired release.
if rawget(_G, "HyprShortcuts") and HyprShortcuts.replaces_slots then
    local launch = hl.dsp.exec_cmd('"$HOME/.local/bin/bro" bigbro')
    local path = runtime and runtime .. "/bro-bigbro-key"
    local release, timer, generation = nil, nil, 0
    local pressed = false
    local function mark(state)
        local file = path and io.open(path .. ".next", "w")
        if file then file:write(state); file:close(); os.rename(path .. ".next", path) end
    end
    local function finish(state)
        generation = generation + 1
        pressed = false
        mark(state)
        if timer then timer:set_enabled(false); timer = nil end
    end
    local function up()
        if pressed then finish(timer and "tap" or "up") end
    end
    local function down()
        local slot = HyprShortcuts.by_id["bigbro.open"]
        -- Registry aliases share this callback, but only the original has a matching key-up.
        for _, extra in ipairs(HyprShortcuts.binds or {}) do
            if extra.kb and extra.alias_of == "bigbro.open" then return hl.dispatch(launch) end
        end
        if release and slot and slot.effective == "SUPER + B" then
            up()
            pressed = true
            mark("down")
            local press = generation
            timer = hl.timer(function()
                if generation == press then
                    timer = nil
                    mark("hold")
                end
            end, { timeout = 300, type = "oneshot" })
        end
        hl.dispatch(launch)
    end
    hl.bind("SUPER + B", down, { action = "bigbro.open", since = 2, description = "Open Big Bro" })
    local slot = HyprShortcuts.by_id["bigbro.open"]
    if slot and slot.kb and slot.effective == "SUPER + B" and path then
        finish("up")
        release = hl.__shortcuts_raw.bind("SUPER + B", up, { release = true, locked = true })
        -- With Super still held, Escape would otherwise start the force-quit picker.
        local picker = HyprShortcuts.by_id["window.kill_picker"]
        if picker and picker.kb and picker.effective == "SUPER + Escape" then
            local original = picker.dispatcher
            hl.bind("SUPER + Escape", function()
                if pressed then finish("cancel") else hl.dispatch(original) end
            end, { action = "window.kill_picker" })
        end
    end
end
