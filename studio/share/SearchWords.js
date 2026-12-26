.pragma library

// Keep on, off and stop. They distinguish a switch from its page.
const filler = ["a", "an", "the", "my", "me", "please", "how", "do", "i", "can",
                "make", "turn", "change", "different", "what", "is", "show", "to"]

const pages = {
    wallpapers: ["desktop background", "wallpaper"],
    appearance: ["text and icons", "fonts", "typefaces"],
    fit: ["mouse pointer"],
    bigbro: ["voice and tools", "assistant"],
    backpack: ["backup", "backups", "restore files"],
    boot: ["startup"],
    arcade: ["games"],
    workspaces: ["desktop count"],
    power: ["shutdown"],
    mouse: ["pointer", "mouse trail", "mouse trails", "cursor effects"],
    drip: ["window motion", "window animations"],
    kickflip: ["workspace cube", "switch desktops"],
    topshelf: ["taskbar", "desktop bar", "top bar", "bar pieces", "add a piece", "saved bars", "arrange bar"],
    bouncer: ["lock screen", "screen lock"],
    notices: ["alerts", "do not disturb"],
    boombox: ["system sounds", "sound effects"],
    bruddy: ["pet"],
    zone: ["idle screen"],
    saving: ["battery saver"],
    holidays: ["holiday", "holidays", "christmas", "snow", "fireworks", "new year", "new years eve"],
    "low-hp": ["battery", "low battery", "critical battery", "hp", "low hp", "health", "red edges", "red screen"],
    apps: ["installed apps"],
    updates: ["system updates"],
    clock: ["date and time", "set clock", "set time", "wrong time"]
}

// Give broad terms to the control that sets up the others.
// A more specific name like "meter style" still goes to that control.
const controls = {
    "bigbro.bigbro.voice": ["voice", "big bro voice", "speak during checks", "speak while i wait"],
    "bigbro.bigbro.do_it": ["do it when i say it", "from the couch", "spoken requests", "wait for enter"],
    "bigbro.bigbro.hey_bro": ["hey bro", "voice activation", "listen for hey bro"],
    "bigbro.bigbro.wake_phrase": ["wake word", "wake phrase", "custom wake word", "change hey bro", "rename hey bro"],
    "bigbro.bigbro.t3_aloud": ["read aloud", "read messages aloud", "read t3 aloud"],
    "topshelf.meter_layout": ["meter", "meters", "bar meters", "meter design", "start from", "meter sets"],
    "topshelf.clock_pm": ["pm as a dot", "clock dot", "am pm"],
    "topshelf.clock_style": ["clock forms", "clock looks", "time format"],
    "topshelf.workspaces": ["workspace icons", "workspace looks"],
    "topshelf.show_usage": ["usage", "usage piece", "show usage"],
    "topshelf.weather": ["weather", "weather piece"],
    "topshelf.meter_style": ["meter style", "meter looks", "meter rings"],
    "topshelf.segments": ["segments", "meter segments"],
    "topshelf.meter_colors": ["meter colors"],
    "topshelf.opacity": ["see-through", "transparent bar", "see-through bar", "bar transparency", "translucent bar", "solid bar"],
    "topshelf.battery_skin": ["battery", "battery icon"],
    "topshelf.clock_position": ["clock", "move clock"],
    "appearance.fit.font_ui_size": ["text size", "font size", "bigger text", "smaller text", "larger text", "bigger font", "smaller font"],
    "appearance.fit.font_mono_size": ["terminal text size", "terminal font size"],
    "fit.size": ["cursor size", "pointer size", "bigger cursor", "smaller cursor", "larger cursor", "bigger pointer", "smaller pointer"],
    "mouse.effect": ["mouse trail color", "pointer trail color", "cursor trail", "mouse trail off"],
    "kickflip.enabled": ["cube", "stop cube", "disable cube", "cube off", "cube on", "workspace cube off", "stop workspace cube", "plain slide"],
    "windows._resolved.looks.glass": ["glass", "window glass", "glass presets", "see-through windows", "transparent windows", "frosted glass", "solid windows"],
    "windows._resolved.looks.borders": ["window borders", "border presets", "rainbow border", "rainbow borders", "window outline"],
    "windows._resolved.looks.glow": ["window glow", "glow presets"],
    "windows._resolved.looks.shape": ["window shape", "shape presets", "rounded corners", "square corners"],
    "windows._resolved.looks.wobble": ["wobbly windows", "wobble presets", "jelly windows"],
    "windows.window.border_colors": ["own border colors", "rainbow border colors"],
    "windows.window.border_period": ["rainbow speed", "rainbow turn", "border speed"],
    "windows.window.border_fps": ["rainbow smoothness", "border smoothness", "rotating colors"],
    "drip.open_pool": ["window opening", "opening effect", "open animation", "shuffle opening effects"],
    "drip.close_pool": ["window closing", "closing effect", "close animation", "burn windows", "shuffle closing effects"],
    "notices.quiet": ["quieter notifications", "mute notifications", "silence alerts", "pause notifications", "quiet time"],
    "wallpapers.wallpaper.crossfade": ["wallpaper fade", "crossfade", "wallpaper fade speed", "wallpaper transition speed", "quick wallpaper fade", "faster wallpaper fade", "faster deck switch"],
    "boot.dropin.limine.timeout": ["bootloader", "bootloader menu", "boot menu"],
    "boot.dropin.limine.style": ["bootloader", "boot menu", "boot menu style"],
    "boot.dropin.limine.branding": ["boot menu title"],
    "boot.dropin.limine.wallpaper": ["boot menu background"],
    "boot.dropin.limine.resolution": ["boot menu resolution"],
    "bouncer.background": ["lock screen background", "lock screen wallpaper", "lock screen picture"],
    "boombox.login_chime": ["startup sound", "plays on startup", "startup music", "login sound", "sign in sound", "boot sound"],
    "bruddy.enabled": ["little bro off", "little bro on", "disable little bro", "hide little bro", "pet off", "pet on"]
}

const links = {
    Launcher: ["app launcher"],
    Notifications: ["notification rules"],
    Devices: ["hardware"],
    Afterglow: ["night light", "blue light"],
    Mixer: ["volume", "sound level"]
}
