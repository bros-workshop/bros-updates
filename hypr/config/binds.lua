-- HyprBro base keybinds. Add or change yours in
-- ~/.config/hypr/local/*.lua (to replace a key from here: hl.unbind("SUPER + Q") first, then bind it).
-- Every key here shows up in the Shortcuts overlay (SUPER + /), where you can also remap them.
--
-- Every bind below names what it does: { action = "window.close" }. A second default key for the same action adds
-- slot = "w" (its id is then "window.close#w"). Your remaps are saved against these names, not against the keys,
-- so they stay with the right action if a release ever moves a default key. The key written on each line is the
-- classic key; changing it here is not how a default moves (hypr/config/shortcut-editions.json is). Components
-- (Bouncer's lock, Top Shelf's panel, Peace Out's menu) bind the same action again to take a key over.
local mainMod = "SUPER"
local noctCall = "noctalia msg "
-- uwsm sessions start apps as systemd units; plain sessions just exec them
local launchPrefix = (os.getenv("UWSM_WAIT_VARNAMES") or (os.getenv("DESKTOP_SESSION") or ""):find("uwsm")) and "uwsm app -- " or ""
local HOME = os.getenv("BROS_HOUSE") or os.getenv("HOME")

-- AZERTY fix: the number-row keys emit symbols (& é " ' ...) without Shift, so
-- binding to the digit characters fails. Bind by physical keycode instead.
-- Digit d -> evdev keycode: 1..9 => 10..18, 0 => 19
local function digitCode(d)
    return "code:" .. (d == 0 and 19 or (9 + d))
end

---------------------------
---- WINDOW MANAGEMENT ----
---------------------------

-- Window manipulation
hl.bind(mainMod .. " + Escape",      hl.dsp.exec_cmd("hyprctl kill"), { action = "window.kill_picker" })
hl.bind(mainMod .. " + Q",           hl.dsp.window.close(), { action = "window.close" })
hl.bind(mainMod .. " + ALT + Space", hl.dsp.window.float({ action = "toggle" }), { action = "window.float_toggle" })
hl.bind(mainMod .. " + F",           hl.dsp.window.fullscreen(), { action = "window.fullscreen_toggle" })
hl.bind(mainMod .. " + J",           hl.dsp.layout("togglesplit"), { action = "layout.split_toggle" })

-- Move the active window
hl.bind(mainMod .. " + Left",  hl.dsp.window.move({ direction = "l" }), { action = "window.move.left" })
hl.bind(mainMod .. " + Right", hl.dsp.window.move({ direction = "r" }), { action = "window.move.right" })
hl.bind(mainMod .. " + Up",    hl.dsp.window.move({ direction = "u" }), { action = "window.move.up" })
hl.bind(mainMod .. " + Down",  hl.dsp.window.move({ direction = "d" }), { action = "window.move.down" })
hl.bind("ALT + Tab", hl.dsp.exec_cmd("python " .. HOME .. "/.config/hypr/scripts/window-picker.py"), { action = "windows.picker" })
hl.bind(mainMod .. " + Tab",   hl.dsp.exec_cmd(noctCall .. "window-switcher"), { action = "windows.switcher" })

-- Move active window around workspaces & monitors
local function carryWindow(direction, workspaceOnly)
    local relative = direction == "l" and "m-1" or "m+1"
    local toWorkspace = hl.dsp.window.move({ workspace = relative, follow = true })
    local toMonitor = hl.dsp.window.move({ monitor = direction })
    return function()
        if not workspaceOnly and hl.get_monitor(direction) then
            return hl.dispatch(toMonitor)
        end
        -- Resolve the plugin at keypress time so Bail, reload and unload are safe.
        local cube = hl.plugin.kickflip
        if cube and cube.move_window and cube.move_window(direction) then return end
        return hl.dispatch(toWorkspace)
    end
end

hl.bind(mainMod .. " + SHIFT + Up",                   hl.dsp.window.move({ monitor = "u" }), { action = "window.to_monitor.up" })
-- Base fallback when the Kickflip fragment is absent. The fragment binds the same actions again
-- (window.carry.left and window.carry.right), which replaces these.
for _, side in ipairs({ { "Left", "l" }, { "Right", "r" } }) do
    hl.bind(mainMod .. " + SHIFT + " .. side[1], carryWindow(side[2], false),
        { description = "Carry window " .. side[1]:lower() .. " to monitor or workspace", action = "window.carry." .. side[1]:lower() })
end
hl.bind(mainMod .. " + SHIFT + Down",                 hl.dsp.window.move({ monitor = "d" }), { action = "window.to_monitor.down" })
hl.bind(mainMod .. " + SHIFT + " .. digitCode(1),     hl.dsp.window.move({ monitor = MONITOR1 }), { action = "window.to_monitor.1" })
hl.bind(mainMod .. " + SHIFT + " .. digitCode(2),     hl.dsp.window.move({ monitor = MONITOR2 }), { action = "window.to_monitor.2" })
hl.bind(mainMod .. " + SHIFT + " .. digitCode(3),     hl.dsp.window.move({ monitor = MONITOR3 }), { action = "window.to_monitor.3" })
hl.bind(mainMod .. " + SHIFT + mouse_up",             hl.dsp.window.move({ monitor   = "-1" }), { action = "window.to_monitor.previous" })
hl.bind(mainMod .. " + SHIFT + mouse_down",           hl.dsp.window.move({ monitor   = "+1" }), { action = "window.to_monitor.next" })
hl.bind(mainMod .. " + CONTROL + SHIFT + Right",      carryWindow("r", true), { description = "Carry window to the next workspace", action = "window.carry_workspace.right" })
hl.bind(mainMod .. " + CONTROL + SHIFT + Left",       carryWindow("l", true), { description = "Carry window to the previous workspace", action = "window.carry_workspace.left" })
hl.bind(mainMod .. " + CONTROL + SHIFT + mouse_up",   hl.dsp.window.move({ workspace = "m-1" }), { action = "window.to_workspace.previous" })
hl.bind(mainMod .. " + CONTROL + SHIFT + mouse_down", hl.dsp.window.move({ workspace = "m+1" }), { action = "window.to_workspace.next" })
for i = 1, NUM_WPM do
    local key = i % 10
    hl.bind(mainMod .. " + SHIFT + CONTROL + " .. digitCode(key), hl.dsp.window.move({ workspace = "m~" .. i }),
        { action = "window.to_workspace." .. i })
end
for i = 1, NUM_WPM do
    local key = i % 10
    hl.bind(mainMod .. " + SHIFT + ALT + " .. digitCode(key), hl.dsp.window.move({ workspace = "m~" .. i, follow = false }),
        { action = "window.to_workspace_quietly." .. i })
end

-- Move & Resize with mouse
hl.bind(mainMod .. " + mouse:272", hl.dsp.window.drag(), { action = "window.drag" })
hl.bind(mainMod .. " + mouse:273", hl.dsp.window.resize(), { action = "window.resize" })

-- Zoom
local function zoomfunction(value)
    local zoomvalue = hl.get_config("cursor:zoom_factor")
    if (zoomvalue + value) > 3.0 then
        hl.config({ cursor = { zoom_factor = 3.0 } })
    elseif (zoomvalue + value) < 1.0 then
        hl.config({ cursor = { zoom_factor = 1.0 } })
    else
        hl.config({ cursor = { zoom_factor = zoomvalue + value } })
    end
end
hl.bind(mainMod .. " + Minus", function() zoomfunction(-0.3) end, { repeating = true, action = "zoom.out" })
hl.bind(mainMod .. " + Plus", function() zoomfunction(0.3) end, { repeating = true, action = "zoom.in" })

--# Zoom with keypad
hl.bind(mainMod .. " + code:82", function() zoomfunction(-0.3) end, { repeating = true, action = "zoom.out", slot = "keypad" })
hl.bind(mainMod .. " + code:86", function() zoomfunction(0.3) end, { repeating = true, action = "zoom.in", slot = "keypad" })


------------------
---- LAUNCHER ----
------------------

hl.bind(mainMod .. " + Return",     hl.dsp.exec_cmd(launchPrefix .. TERMINAL), { action = "apps.terminal" })
hl.bind(mainMod .. " + E",          hl.dsp.exec_cmd(launchPrefix .. FILE_MANAGER), { action = "apps.files" })
hl.bind(mainMod .. " + T",          hl.dsp.exec_cmd(launchPrefix .. EDITOR), { action = "apps.editor" })
hl.bind(mainMod .. " + C",          hl.dsp.exec_cmd(launchPrefix .. CALCULATOR), { action = "apps.calculator" })
hl.bind("XF86Calculator",           hl.dsp.exec_cmd(launchPrefix .. CALCULATOR), { action = "apps.calculator", slot = "key" })
hl.bind(mainMod .. " + W",          hl.dsp.window.close(), { action = "window.close", slot = "w" })
hl.bind("CONTROL + SHIFT + Escape", hl.dsp.exec_cmd(launchPrefix .. "missioncenter"), { action = "apps.system_monitor" })
hl.bind(mainMod .. " + Z",          hl.dsp.exec_cmd(noctCall .. "settings-toggle"), { action = "shell.settings" })
hl.bind(mainMod .. " + X",          hl.dsp.exec_cmd(noctCall .. "panel-toggle control-center"), { action = "quick_controls.open" })
hl.bind(mainMod .. " + SHIFT + X",  hl.dsp.exec_cmd(launchPrefix .. '"$HOME/.local/bin/bro" studio'), { action = "studio.open" })
-- New actions have no default on the classic map. Keep the edition-1 slots above for Undo.
hl.bind(mainMod .. " + T",          hl.dsp.exec_cmd(launchPrefix .. '"$HOME/.local/bin/bro" toggles'), { action = "toggles.open", since = 2 })
hl.bind(mainMod .. " + SHIFT + H",  hl.dsp.exec_cmd(launchPrefix .. '"$HOME/.local/bin/bro" hardware'), { action = "hardware.open", since = 2 })
hl.bind("ALT + W",                  hl.dsp.exec_cmd(launchPrefix .. '"$HOME/.local/bin/bro" welcome wordcraft'), { action = "apps.wordcraft", since = 2 })
hl.bind("ALT + I",                  hl.dsp.exec_cmd(launchPrefix .. BROWSER), { action = "apps.browser", since = 2 })
hl.bind(mainMod .. " + Space",      hl.dsp.exec_cmd(noctCall .. "panel-toggle launcher"), { action = "launcher.open" })
hl.bind(mainMod .. " + period",     hl.dsp.exec_cmd(noctCall .. "panel-toggle launcher /emo"), { action = "launcher.emoji" })
hl.bind(mainMod .. " + L",          hl.dsp.exec_cmd(noctCall .. "session lock"), { action = "session.lock" })
hl.bind(mainMod .. " + ALT + C",    hl.dsp.exec_cmd(noctCall .. "panel-toggle session"), { action = "session.menu" })

---------------------------
---- HARDWARE CONTROLS ----
---------------------------

-- Audio
hl.bind("XF86AudioRaiseVolume", hl.dsp.exec_cmd(noctCall .. "volume-up"),   { locked = true, repeating = true, action = "audio.volume_up" })
hl.bind("XF86AudioLowerVolume", hl.dsp.exec_cmd(noctCall .. "volume-down"), { locked = true, repeating = true, action = "audio.volume_down" })
hl.bind("XF86AudioMute",        hl.dsp.exec_cmd(noctCall .. "volume-mute"), { locked = true, action = "audio.mute" })
hl.bind("XF86AudioMicMute",     hl.dsp.exec_cmd(noctCall .. "mic-mute"),    { locked = true, action = "audio.mic_mute" })

-- Media
hl.bind("XF86AudioPlay",  hl.dsp.exec_cmd(noctCall .. "media toggle"),   { locked = true, action = "media.play_pause" })
hl.bind("XF86AudioPause", hl.dsp.exec_cmd(noctCall .. "media toggle"),   { locked = true, action = "media.play_pause", slot = "pause" })
hl.bind("XF86AudioNext",  hl.dsp.exec_cmd(noctCall .. "media next"),     { locked = true, action = "media.next" })
hl.bind("XF86AudioPrev",  hl.dsp.exec_cmd(noctCall .. "media previous"), { locked = true, action = "media.previous" })

-- Brightness
hl.bind("XF86MonBrightnessUp",   hl.dsp.exec_cmd(noctCall .. "brightness-up"),   { locked = true, repeating = true, action = "display.brightness_up" })
hl.bind("XF86MonBrightnessDown", hl.dsp.exec_cmd(noctCall .. "brightness-down"), { locked = true, repeating = true, action = "display.brightness_down" })

-------------------
---- UTILITIES ----
-------------------

-- Screen Capture
hl.bind(mainMod .. " + P",     hl.dsp.exec_cmd("hyprpicker -a -n"), { action = "capture.color_picker" })
local regionShot = noctCall .. "screenshot-region --format png --no-confirm-region --no-annotate --no-pipe-to-command "
local copyRegionShot = regionShot .. "--copy-to-clipboard --no-save-to-file"
hl.bind("Print", hl.dsp.exec_cmd(copyRegionShot), { action = "capture.region_to_clipboard" })
hl.bind("Sys_Req", hl.dsp.exec_cmd(copyRegionShot), { action = "capture.region_to_clipboard", slot = "sysrq" })
hl.bind("XF86SelectiveScreenshot", hl.dsp.exec_cmd(copyRegionShot), { action = "capture.region_to_clipboard", slot = "selective" })
hl.bind("SHIFT + Print", hl.dsp.exec_cmd(regionShot .. '--save-to-file --no-copy-to-clipboard --directory "$HOME/Pictures/Screenshots"'),
    { action = "capture.region_to_file" })
hl.bind(mainMod .. " + Print", hl.dsp.exec_cmd(noctCall .. "screenshot-fullscreen"), { action = "capture.full_screen" })

-- Theming and Wallpaper
hl.bind(mainMod .. " + SHIFT + W", hl.dsp.exec_cmd(noctCall .. "panel-toggle wallpaper"), { action = "wallpaper.panel" })

-- Clipboard
hl.bind(mainMod .. " + V", hl.dsp.exec_cmd(noctCall .. "panel-toggle clipboard"), { action = "clipboard.history" })

-- Notifications
hl.bind(mainMod .. " + A", hl.dsp.exec_cmd(noctCall .. "panel-toggle control-center notifications"), { action = "notifications.open" })

-------------------------------
---- WORKSPACES & MONITORS ----
-------------------------------

-- Focus on monitors: the one named in MONITOR1..3, or else the first, second or third from the left. With one monitor,
-- or without that one, workspace N instead, like SUPER + SHIFT + N.
local function goToMonitor(n)
    return function()
        local name, there = _G["MONITOR" .. n], nil
        if type(name) == "string" and name ~= "" then
            there = hl.get_monitor(name)
        else
            local all = hl.get_monitors()
            table.sort(all, function(a, b) return a.x < b.x or a.x == b.x and a.y < b.y end)
            there = all[2] and all[n]
        end
        hl.dispatch(hl.dsp.focus(there and { monitor = there.name } or { workspace = "m~" .. n }))
    end
end
for n = 1, 3 do
    hl.bind(mainMod .. " + " .. digitCode(n), goToMonitor(n),
        { description = "Go to monitor " .. n .. ", or workspace " .. n .. " without it", action = "monitor.focus." .. n })
end

-- Focus on workspace number
-- Absolute
for i = 1, NUM_WPM do
    local key = i % 10
    hl.bind(mainMod .. " + ALT + " .. digitCode(key), hl.dsp.focus({ workspace = i }), { action = "workspace.go." .. i })
end
-- Relative
for i = 1, NUM_WPM do
    local key = i % 10
    hl.bind(mainMod .. " + CONTROL + " .. digitCode(key), hl.dsp.focus({ workspace = "m~" .. i }), { action = "workspace.go_on_monitor." .. i })
end

-- Move to adjacent workspaces and next empty on a given monitor
hl.bind(mainMod .. " + CONTROL + Right",       hl.dsp.focus({ workspace = "m+1" }), { action = "workspace.next" })
hl.bind(mainMod .. " + CONTROL + Left",        hl.dsp.focus({ workspace = "m-1" }), { action = "workspace.previous" })
hl.bind(mainMod .. " + CONTROL + Down",        hl.dsp.focus({ workspace = "emptym" }), { action = "workspace.next_empty" })

-- Scroll through existing workspaces & monitors. The Ctrl wheel goes the other way round, as it always has:
-- these are the same actions as the arrow keys above, so they are slots of workspace.next and workspace.previous.
hl.bind(mainMod .. " + mouse_down",           hl.dsp.focus({ workspace = "m-1" }), { action = "workspace.previous", slot = "wheel" })
hl.bind(mainMod .. " + mouse_up",             hl.dsp.focus({ workspace = "m+1" }), { action = "workspace.next", slot = "wheel" })
hl.bind(mainMod .. " + CONTROL + mouse_up",   hl.dsp.focus({ workspace = "m-1" }), { action = "workspace.previous", slot = "ctrl_wheel" })
hl.bind(mainMod .. " + CONTROL + mouse_down", hl.dsp.focus({ workspace = "m+1" }), { action = "workspace.next", slot = "ctrl_wheel" })

-- Special workspace (scratchpad)
hl.bind(mainMod .. " + SHIFT + S", hl.dsp.window.move({ workspace = "special" }), { action = "scratchpad.send" })
hl.bind(mainMod .. " + S",         hl.dsp.workspace.toggle_special(), { action = "scratchpad.toggle" })

-- Show the wallpaper on a dedicated workspace, then return on the next press.
local function toggleDesktop()
    local active = hl.get_active_workspace()
    local target = active and active.name == "desktop" and "previous" or "name:desktop"
    hl.dispatch(hl.dsp.focus({ workspace = target }))
end

hl.bind(mainMod .. " + D", toggleDesktop, { action = "desktop.peek" })

-- Set absolute opacity on the focused window in every focus state.
for step = 1, 10 do
    local value = string.format("%.1f override", step / 10)
    hl.bind("CONTROL + SHIFT + " .. digitCode(step % 10), hl.dsp.window.set_prop({
        window = "active", prop = "opacity", value = table.concat({ value, value, value }, " "),
    }), { action = "window.opacity." .. (step * 10) })
end


-- Screen effects: SUPER + ALT + S cycles Off -> CRT -> Chromatic aberration -> Off.
-- Always starts Off after login or a config reload, so color work is never affected by accident.
local screenEffects = {
    { name = "Off", path = "" },
    { name = "CRT", path = HOME .. "/.config/hypr/shaders/crt.frag" },
    { name = "Chromatic aberration", path = HOME .. "/.config/hypr/shaders/chromatic.frag" },
}
local screenEffectIndex = 1
hl.bind(mainMod .. " + ALT + S", function()
    screenEffectIndex = screenEffectIndex % #screenEffects + 1
    local effect = screenEffects[screenEffectIndex]
    hl.config({ decoration = { screen_shader = effect.path } })
    hl.notification.create({ text = "Screen effect: " .. effect.name, timeout = 1500 })
end, { action = "effects.screen_cycle" })
-- SUPER + ALT + SHIFT + S: panic switch, always turns screen effects off
hl.bind(mainMod .. " + ALT + SHIFT + S", function()
    screenEffectIndex = 1
    hl.config({ decoration = { screen_shader = "" } })
    hl.notification.create({ text = "Screen effect: Off", timeout = 1500 })
end, { action = "effects.screen_off" })

-- (The cursor plasma toggle comes from the fluid component's fragment: SUPER + ALT + F.)

-- Shortcuts overlay: see, search and change every shortcut. (SUPER + / , i.e. SUPER + ?)
hl.bind(mainMod .. " + slash", hl.dsp.exec_cmd("python " .. HOME .. "/.config/hypr/scripts/shortcuts.py"), { description = "Show all shortcuts (this window)", action = "shortcuts.overlay" })

-- Quick search bar: G for Google; start with "wiki " for Wikipedia. Prefixes: ~/.config/hypr/search.toml
hl.bind(mainMod .. " + G", hl.dsp.exec_cmd("python " .. HOME .. "/.config/hypr/scripts/search.py"), { description = "Search the web", action = "search.web" })
