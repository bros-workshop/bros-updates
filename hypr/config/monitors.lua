-- Monitor wiki https://wiki.hypr.land/Configuring/Basics/Monitors/
-- Catch-all for any screen. bro install writes your actual screens (from the rig: high refresh rates,
-- a sensible scale) to local/monitors.lua once; edit that file, not this one.
hl.monitor({
    output    = "",
    mode      = "preferred",
    position  = "auto",
    scale     = "auto",
})
