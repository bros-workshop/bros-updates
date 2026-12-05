-- Config for the NESTED test Hyprland only (walkthrough/test/nested.sh starts it with -c). No autostart, no env
-- export, no Xwayland. Shots are taken of the headless output HBRO (WALK_MODE at WALK_SCALE, default 1920x1080 at 1).
hl.monitor({ output = "WAYLAND-1", mode = "preferred", position = "0x0", scale = 1 })
hl.monitor({ output = "HBRO", mode = "@MODE@", position = "3000x0", scale = @SCALE@ })   -- nested.sh fills these in
hl.config({
    general = { gaps_in = 4, gaps_out = 10, border_size = 2 },
    decoration = { rounding = 12, blur = { enabled = true, size = 6, passes = 3 } },
    animations = { enabled = false },
    misc = { disable_hyprland_logo = true, force_default_wallpaper = 0, disable_splash_rendering = true,
             background_color = "rgba(1b1030ff)" },
    ecosystem = { no_update_news = true, no_donation_nag = true },
    xwayland = { enabled = false },
    input = { follow_mouse = 0 },
    cursor = { invisible = true },
})
hl.window_rule({ name = "walk-no-maximize", match = { class = ".*" }, suppress_event = "maximize" })
hl.layer_rule({ name = "walk-overlay", match = { namespace = "^bro-tutorial$" }, no_anim = true })
