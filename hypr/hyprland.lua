-- HyprBro base config (shipped by `bro install`, for CachyOS with Hyprland 0.57).
--
--   config/*.lua    HyprBro's base. `bro update` refreshes these, but a file you changed is never
--                   overwritten (the new version lands next to it as <file>.hyprbro-new).
--   local/*.lua     YOURS: monitors, extra binds, anything. Loaded last, so it wins. Never touched.
--   hyprbro/*.lua   component fragments (written by `bro install`, one per component; don't edit).
--   hyprbro.lua     the loader: fragments + local/ + the panic key (SUPER+CTRL+ALT+B) + crash guard.

-- Must load first: records every shortcut for the Shortcuts overlay (SUPER + /).
local shortcutsOk, shortcutsErr = pcall(require, "config.shortcuts")
if not shortcutsOk then print("shortcuts.lua failed: " .. tostring(shortcutsErr)) end
-- Observe keyboard options from the base and personal config before applying a saved Caps choice.
local capsOK, capsFinish = pcall(function() return require("config.caps").begin(hl) end)
-- Learn the display settings below, to take the laptop's screen off the desktop and bring it back as it was.
local lidOK, lidFinish = pcall(function() return require("config.lid").begin(hl) end)

require("config.variables")
require("config.colors")
require("config.animations")
require("config.autostart")
require("config.decorations")
require("config.environment")
require("config.inputs")
require("config.binds")
require("config.misc")
require("config.monitors")
require("config.windowrules")
require("config.workspaces")

-- HyprBro: component fragments, your local/ overlay, panic key, crash guard (never raises).
pcall(require, "hyprbro")

-- Shortcuts overlay: apply shortcuts added in the overlay (needs every other bind registered first).
if HyprShortcuts and HyprShortcuts.apply_added then pcall(HyprShortcuts.apply_added) end
if lidOK then pcall(lidFinish) end
if capsOK then pcall(function() HyprBroCaps = capsFinish(HyprShortcuts) end) end
