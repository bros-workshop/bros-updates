-- Input configuration. Personal tweaks (sensitivity, accel_profile = "flat", natural scrolling)
-- go in local/*.lua.
hl.config({
    input = {
        touchpad = { disable_while_typing = true },
    },
    -- Uncomment the section below to enable software cursors; this can help with cursor display or behavior issues
    -- cursor = {
    --     no_hardware_cursors = 1,
    -- },
})

hl.gesture({ fingers = 4, direction = "horizontal", action = "workspace" })
hl.gesture({ fingers = 3, direction = "up",         action = "close" })       -- flick it up into the flames
hl.gesture({ fingers = 3, direction = "down",       action = "fullscreen" })  -- bring it closer
hl.gesture({ fingers = 3, direction = "horizontal", action = "workspace" })
