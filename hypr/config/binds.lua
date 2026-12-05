-- HyprBro base keybinds. Add or change yours in
-- ~/.config/hypr/local/*.lua (to replace a key from here: hl.unbind("SUPER + Q") first, then bind it).
-- Every key here shows up in the Shortcuts overlay (SUPER + /), where you can also remap them.
local mainMod = "SUPER"
local noctCall = "noctalia msg "
-- uwsm sessions start apps as systemd units; plain sessions just exec them
local launchPrefix = (os.getenv("UWSM_WAIT_VARNAMES") or (os.getenv("DESKTOP_SESSION") or ""):find("uwsm")) and "uwsm app -- " or ""
local HOME = os.getenv("HOME")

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
hl.bind(mainMod .. " + Escape",      hl.dsp.exec_cmd("hyprctl kill"))
hl.bind(mainMod .. " + Q",           hl.dsp.window.close())
hl.bind(mainMod .. " + ALT + Space", hl.dsp.window.float({ action = "toggle" }))
hl.bind(mainMod .. " + F",           hl.dsp.window.fullscreen())
hl.bind(mainMod .. " + J",           hl.dsp.layout("togglesplit"))

-- Move the active window
hl.bind(mainMod .. " + Left",  hl.dsp.window.move({ direction = "l" }))
hl.bind(mainMod .. " + Right", hl.dsp.window.move({ direction = "r" }))
hl.bind(mainMod .. " + Up",    hl.dsp.window.move({ direction = "u" }))
hl.bind(mainMod .. " + Down",  hl.dsp.window.move({ direction = "d" }))
hl.bind("ALT + Tab", hl.dsp.exec_cmd("python " .. HOME .. "/.config/hypr/scripts/window-picker.py"))
hl.bind(mainMod .. " + Tab",   hl.dsp.exec_cmd(noctCall .. "window-switcher"))

-- Move active window around workspaces & monitors
hl.bind(mainMod .. " + SHIFT + Up",                   hl.dsp.window.move({ monitor = "u" }))
hl.bind(mainMod .. " + SHIFT + Right",                hl.dsp.window.move({ monitor = "r" }))
hl.bind(mainMod .. " + SHIFT + Left",                 hl.dsp.window.move({ monitor = "l" }))
hl.bind(mainMod .. " + SHIFT + Down",                 hl.dsp.window.move({ monitor = "d" }))
hl.bind(mainMod .. " + SHIFT + " .. digitCode(1),     hl.dsp.window.move({ monitor = MONITOR1 }))
hl.bind(mainMod .. " + SHIFT + " .. digitCode(2),     hl.dsp.window.move({ monitor = MONITOR2 }))
hl.bind(mainMod .. " + SHIFT + " .. digitCode(3),     hl.dsp.window.move({ monitor = MONITOR3 }))
hl.bind(mainMod .. " + SHIFT + mouse_up",             hl.dsp.window.move({ monitor   = "-1" }))
hl.bind(mainMod .. " + SHIFT + mouse_down",           hl.dsp.window.move({ monitor   = "+1" }))
hl.bind(mainMod .. " + CONTROL + SHIFT + Right",      hl.dsp.window.move({ workspace = "m+1" }))
hl.bind(mainMod .. " + CONTROL + SHIFT + Left",       hl.dsp.window.move({ workspace = "m-1" }))
hl.bind(mainMod .. " + CONTROL + SHIFT + mouse_up",   hl.dsp.window.move({ workspace = "m-1" }))
hl.bind(mainMod .. " + CONTROL + SHIFT + mouse_down", hl.dsp.window.move({ workspace = "m+1" }))
for i = 1, NUM_WPM do
    local key = i % 10
    hl.bind(mainMod .. " + SHIFT + CONTROL + " .. digitCode(key), hl.dsp.window.move({ workspace = "m~" .. i }))
end
for i = 1, NUM_WPM do
    local key = i % 10
    hl.bind(mainMod .. " + SHIFT + ALT + " .. digitCode(key), hl.dsp.window.move({ workspace = "m~" .. i, follow = false }))
end

-- Move & Resize with mouse
hl.bind(mainMod .. " + mouse:272", hl.dsp.window.drag())
hl.bind(mainMod .. " + mouse:273", hl.dsp.window.resize())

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
hl.bind(mainMod .. " + Minus", function() zoomfunction(-0.3) end, { repeating = true})
hl.bind(mainMod .. " + Plus", function() zoomfunction(0.3) end, { repeating = true })

--# Zoom with keypad
hl.bind(mainMod .. " + code:82", function() zoomfunction(-0.3) end, { repeating = true })
hl.bind(mainMod .. " + code:86", function() zoomfunction(0.3) end, { repeating = true })


------------------
---- LAUNCHER ----
------------------

hl.bind(mainMod .. " + Return",     hl.dsp.exec_cmd(launchPrefix .. TERMINAL))
hl.bind(mainMod .. " + E",          hl.dsp.exec_cmd(launchPrefix .. FILE_MANAGER))
hl.bind(mainMod .. " + T",          hl.dsp.exec_cmd(launchPrefix .. EDITOR))
hl.bind(mainMod .. " + C",          hl.dsp.exec_cmd(launchPrefix .. CALCULATOR))
hl.bind("XF86Calculator",           hl.dsp.exec_cmd(launchPrefix .. CALCULATOR))
hl.bind(mainMod .. " + W",          hl.dsp.window.close())
hl.bind("CONTROL + SHIFT + Escape", hl.dsp.exec_cmd(launchPrefix .. "missioncenter"))
hl.bind(mainMod .. " + Z",          hl.dsp.exec_cmd(noctCall .. "settings-toggle"))
hl.bind(mainMod .. " + X",          hl.dsp.exec_cmd(noctCall .. "panel-toggle control-center"))
hl.bind(mainMod .. " + SHIFT + X",  hl.dsp.exec_cmd(launchPrefix .. '"$HOME/.local/bin/bro" studio'))
hl.bind(mainMod .. " + Space",      hl.dsp.exec_cmd(noctCall .. "panel-toggle launcher"))
hl.bind(mainMod .. " + period",     hl.dsp.exec_cmd(noctCall .. "panel-toggle launcher /emo"))
hl.bind(mainMod .. " + L",          hl.dsp.exec_cmd(noctCall .. "session lock"))
hl.bind(mainMod .. " + ALT + C",    hl.dsp.exec_cmd(noctCall .. "panel-toggle session"))

---------------------------
---- HARDWARE CONTROLS ----
---------------------------

-- Audio
hl.bind("XF86AudioRaiseVolume", hl.dsp.exec_cmd(noctCall .. "volume-up"),   { locked = true, repeating = true })
hl.bind("XF86AudioLowerVolume", hl.dsp.exec_cmd(noctCall .. "volume-down"), { locked = true, repeating = true })
hl.bind("XF86AudioMute",        hl.dsp.exec_cmd(noctCall .. "volume-mute"), { locked = true })
hl.bind("XF86AudioMicMute",     hl.dsp.exec_cmd(noctCall .. "mic-mute"),    { locked = true })

-- Media
hl.bind("XF86AudioPlay",  hl.dsp.exec_cmd(noctCall .. "media toggle"),   { locked = true })
hl.bind("XF86AudioPause", hl.dsp.exec_cmd(noctCall .. "media toggle"),   { locked = true })
hl.bind("XF86AudioNext",  hl.dsp.exec_cmd(noctCall .. "media next"),     { locked = true })
hl.bind("XF86AudioPrev",  hl.dsp.exec_cmd(noctCall .. "media previous"), { locked = true })

-- Brightness
hl.bind("XF86MonBrightnessUp",   hl.dsp.exec_cmd(noctCall .. "brightness-up"),   { locked = true, repeating = true })
hl.bind("XF86MonBrightnessDown", hl.dsp.exec_cmd(noctCall .. "brightness-down"), { locked = true, repeating = true })

-------------------
---- UTILITIES ----
-------------------

-- Screen Capture
hl.bind(mainMod .. " + P",     hl.dsp.exec_cmd("hyprpicker -a -n"))
local regionShot = noctCall .. "screenshot-region --format png --no-confirm-region --no-annotate --no-pipe-to-command "
local copyRegionShot = regionShot .. "--copy-to-clipboard --no-save-to-file"
hl.bind("Print", hl.dsp.exec_cmd(copyRegionShot))
hl.bind("Sys_Req", hl.dsp.exec_cmd(copyRegionShot))
hl.bind("XF86SelectiveScreenshot", hl.dsp.exec_cmd(copyRegionShot))
hl.bind("SHIFT + Print", hl.dsp.exec_cmd(regionShot .. '--save-to-file --no-copy-to-clipboard --directory "$HOME/Pictures/Screenshots"'))
hl.bind(mainMod .. " + Print", hl.dsp.exec_cmd(noctCall .. "screenshot-fullscreen"))

-- Theming and Wallpaper
hl.bind(mainMod .. " + SHIFT + W", hl.dsp.exec_cmd(noctCall .. "panel-toggle wallpaper"))

-- Clipboard
hl.bind(mainMod .. " + V", hl.dsp.exec_cmd(noctCall .. "panel-toggle clipboard"))

-- Notifications
hl.bind(mainMod .. " + A", hl.dsp.exec_cmd(noctCall .. "panel-toggle control-center notifications"))

-------------------------------
---- WORKSPACES & MONITORS ----
-------------------------------

-- Focus on monitors
hl.bind(mainMod .. " + " .. digitCode(1), hl.dsp.focus({ monitor = MONITOR1 }))
hl.bind(mainMod .. " + " .. digitCode(2), hl.dsp.focus({ monitor = MONITOR2 }))
hl.bind(mainMod .. " + " .. digitCode(3), hl.dsp.focus({ monitor = MONITOR3 }))

-- Focus on workspace number
-- Absolute
for i = 1, NUM_WPM do
    local key = i % 10
    hl.bind(mainMod .. " + ALT + " .. digitCode(key), hl.dsp.focus({ workspace = i }))
end
-- Relative
for i = 1, NUM_WPM do
    local key = i % 10
    hl.bind(mainMod .. " + CONTROL + " .. digitCode(key), hl.dsp.focus({ workspace = "m~" .. i }))
end

-- Move to adjacent workspaces and next empty on a given monitor
hl.bind(mainMod .. " + CONTROL + Right",       hl.dsp.focus({ workspace = "m+1" }))
hl.bind(mainMod .. " + CONTROL + Left",        hl.dsp.focus({ workspace = "m-1" }))
hl.bind(mainMod .. " + CONTROL + Down",        hl.dsp.focus({ workspace = "emptym" }))

-- Scroll through existing workspaces & monitors
hl.bind(mainMod .. " + mouse_down",           hl.dsp.focus({ workspace = "m-1" }))
hl.bind(mainMod .. " + mouse_up",             hl.dsp.focus({ workspace = "m+1" }))
hl.bind(mainMod .. " + CONTROL + mouse_up",   hl.dsp.focus({ workspace = "m-1" }))
hl.bind(mainMod .. " + CONTROL + mouse_down", hl.dsp.focus({ workspace = "m+1" }))

-- Special workspace (scratchpad)
hl.bind(mainMod .. " + SHIFT + S", hl.dsp.window.move({ workspace = "special" }))
hl.bind(mainMod .. " + S",         hl.dsp.workspace.toggle_special())

-- Show the wallpaper on a dedicated workspace, then return on the next press.
local function toggleDesktop()
    local active = hl.get_active_workspace()
    local target = active and active.name == "desktop" and "previous" or "name:desktop"
    hl.dispatch(hl.dsp.focus({ workspace = target }))
end

hl.bind(mainMod .. " + D", toggleDesktop)

-- Set absolute opacity on the focused window in every focus state.
for step = 1, 10 do
    local value = string.format("%.1f override", step / 10)
    hl.bind("CONTROL + SHIFT + " .. digitCode(step % 10), hl.dsp.window.set_prop({
        window = "active", prop = "opacity", value = table.concat({ value, value, value }, " "),
    }))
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
end)
-- SUPER + ALT + SHIFT + S: panic switch, always turns screen effects off
hl.bind(mainMod .. " + ALT + SHIFT + S", function()
    screenEffectIndex = 1
    hl.config({ decoration = { screen_shader = "" } })
    hl.notification.create({ text = "Screen effect: Off", timeout = 1500 })
end)

-- (The cursor plasma toggle comes from the fluid component's fragment: SUPER + ALT + F.)

-- Shortcuts overlay: see, search and change every shortcut. (SUPER + / , i.e. SUPER + ?)
hl.bind(mainMod .. " + slash", hl.dsp.exec_cmd("python " .. HOME .. "/.config/hypr/scripts/shortcuts.py"), { description = "Show all shortcuts (this window)" })

-- Quick search bar: G for Google; start with "wiki " for Wikipedia. Prefixes: ~/.config/hypr/search.toml
hl.bind(mainMod .. " + G", hl.dsp.exec_cmd("python " .. HOME .. "/.config/hypr/scripts/search.py"), { description = "Search the web" })
