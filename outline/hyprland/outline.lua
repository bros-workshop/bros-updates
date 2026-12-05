-- The loader's pin and crash gates select the matching build. Without it the mouse effects use a stand-in arrow.
local status = HyprBro.status
if not HyprBro.paths_used or not status or status.bailed or status.benched or status.pin_blocked then return end
HyprBro.load_plugin("outline")
