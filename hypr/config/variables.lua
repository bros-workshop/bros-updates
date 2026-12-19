-- Default apps: the first one installed wins. Override any of them in local/*.lua (e.g. TERMINAL = "foot").
local function installed(...)
    for _, cmd in ipairs({ ... }) do
        local bin = cmd:match("^(%S+)")
        local f = io.open("/usr/bin/" .. bin, "rb")
        if f then f:close() return cmd end
    end
end

local function pick(...)
    return installed(...) or (select(1, ...))
end

TERMINAL     = pick("kitty", "ghostty", "alacritty", "foot", "konsole", "wezterm")
FILE_MANAGER = pick("dolphin", "nautilus", "thunar", "nemo", "pcmanfm-qt")
BROWSER      = pick("firefox", "zen-browser", "chromium", "brave", "google-chrome-stable", "librewolf")
EDITOR       = installed("gnome-text-editor --new-window", "kate", "mousepad", "gedit", "code") or '"$HOME/.local/bin/bro" pad'
CALCULATOR   = pick("gnome-calculator", "kcalc", "qalculate-gtk", "galculator")

-- Monitors: "" = whatever Hyprland picks. Your real layout lives in local/monitors.lua.
MONITOR1 = ""
MONITOR2 = ""
MONITOR3 = ""
PRIMARY_MONITOR = MONITOR1

-- Workspaces
NUM_WPM = 3 -- Number of workspaces per monitor (Max 10)
