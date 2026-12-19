-- The loader's pin and crash gates select the matching bridge build.
local paths = HyprBro.paths_used
local status = HyprBro.status
if not paths or not status or status.bailed or status.pin_blocked then return end
-- The standalone receiver can reopen work while crash recovery keeps plugins off.
if not status.benched then HyprBro.load_plugin("notices") end

local function quote(value)
    return "'" .. value:gsub("'", "'\\''") .. "'"
end

local lib = paths.lib .. "/notices"
local function start_receiver()
    -- Both events can run on first startup. The receiver's per-instance lock makes this idempotent.
    hl.exec_cmd("HYPRBRO_CONFIG=" .. quote(paths.config) ..
                " HYPRBRO_STATE=" .. quote(paths.state) ..
                " " .. quote(lib .. "/start"))
end

hl.on("hyprland.start", start_receiver)
hl.on("config.reloaded", start_receiver)
