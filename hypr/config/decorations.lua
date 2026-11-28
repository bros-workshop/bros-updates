-- Look and feel configuration

local rainbowBorder = {
    colors = {
        "rgb(ff4545)", "rgb(ff922b)", "rgb(ffdf44)", "rgb(45da72)",
        "rgb(38d9de)", "rgb(5185ff)", "rgb(b669ff)",
    },
    angle = 45,
}

hl.config({
    general = {
        gaps_in = 3,
        gaps_out = 8,
        border_size = 2,
        extend_border_grab_area = 10,
        resize_on_border = true,
        col = {
            active_border = rainbowBorder,
            inactive_border = CACHYGRAY,
        },
    },
    group = {
        col = {
            border_active = rainbowBorder,
            border_inactive = CACHYGRAY,
            border_locked_active = rainbowBorder,
            border_locked_inactive = CACHYGRAY,
        },
        groupbar = {
            col = {
                active = CACHYLGREEN,
                inactive = CACHYGRAY,
                locked_active = CACHYDBLUE,
                locked_inactive = CACHYGRAY,
            },
        },
    },
    decoration = {
        wobble = { enabled = true },
        dim_special = 0.3,
        -- Squircle corners (2 = plain circle, 4 = iOS-style squircle)
        rounding = 14,
        rounding_power = 4,
        -- Rainbow neon glow around the focused window only
        glow = {
            enabled = true,
            range = 14,
            render_power = 2,
            color = rainbowBorder,
            color_inactive = "rgba(00000000)",
        },
        -- Built-in motion blur: moving windows smear/trail (stand-in for the retired hyprtrails plugin)
        motion_blur = {
            enabled = true,
            samples = 7,
        },
        active_opacity = 0.70,
        inactive_opacity = 0.50,
        fullscreen_opacity = 1,
        blur = {
            size = 5,
            passes = 4,
            special = true,
        },
    },
})
