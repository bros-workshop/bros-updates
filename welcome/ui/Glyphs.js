// Glyph names used in welcome/data (tabler-style names, as Customize uses) -> Symbols Nerd Font Mono (Fit's
// glyph font) code points (Material Design Icons). Unknown names fall back to a four-point star.
.pragma library
var map = {
    "route": 0xf0ae2, "bolt": 0xf0241, "star": 0xf04ce, "player-skip-forward": 0xf04ad,
    "rocket": 0xf14de, "leaf": 0xf032a, "crosshair": 0xf01a4, "wand": 0xf0068,
    "device-gamepad-2": 0xf0297, "brand-steam": 0xf04d3, "flask": 0xf0093, "gauge": 0xf0a07, "screen-share": 0xf0379,
    "sword": 0xf0498, "player-play": 0xf093a, "versions": 0xf0328, "cube": 0xf01a6, "world": 0xf059f,
    "brand-firefox": 0xf0239, "brand-chrome": 0xf059f, "shield": 0xf0498, "messages": 0xf0b79,
    "brand-discord": 0xf066f, "brand-telegram": 0xf0369, "message-lock": 0xf0341, "message-circle": 0xf0361,
    "movie": 0xf0fce, "traffic-cone": 0xf0567, "brand-spotify": 0xf075a, "video": 0xf0567, "brush": 0xf00e3,
    "photo-edit": 0xf02e9, "vector-bezier": 0xf0563, "3d-cube-sphere": 0xf01a7, "camera": 0xf0100, "microphone": 0xf036c,
    "wave-sine": 0xf0f2e, "pencil": 0xf03eb, "file-text": 0xf0219, "presentation": 0xf0428, "table": 0xf04eb,
    "briefcase": 0xf00d6, "file-description": 0xf0219, "mail": 0xf0369, "notebook": 0xf03eb, "key": 0xf0341,
    "code": 0xf0169, "brand-vscode": 0xf0169, "brackets": 0xf0c8b, "package": 0xf03d6, "box": 0xf03d6,
    "photo": 0xf02e9, "arrows-right": 0xf0054, "layers-subtract": 0xf0328, "lock": 0xf033e, "fire": 0xf0238,
    "check": 0xf012c, "close": 0xf0156, "left": 0xf0141, "right": 0xf0142, "undo": 0xf054c, "restore": 0xf099b,
    "swipe": 0xf0abf, "swipe-up": 0xf0740, "swipe-down": 0xf073d, "keyboard": 0xf097b, "power": 0xf0425,
    "search": 0xf0349, "terminal": 0xf018d, "folder": 0xf024b, "cursor": 0xf01c0, "mouse": 0xf037d,
    "eye": 0xf06d0, "sparkle": 0xf0674, "shimmer": 0xf1545, "moon": 0xf0594, "apps": 0xf003b, "monitor": 0xf0379,
    "windows": 0xf05b2, "dice": 0xf076e, "hand": 0xf0e46, "tap": 0xf0741, "rotate": 0xf0ec7, "timer": 0xf051f,
    "wifi": 0xf05a9, "home": 0xf02dc, "drive": 0xf02ca, "usb": 0xf129e, "palette": 0xf03d8, "hanger": 0xf02c8, "glasses": 0xf02aa, "ghost": 0xf02a0,
    "layout-navbar": 0xf1513, "dashboard": 0xf0a07, "circle-dot": 0xf02d9, "diamond": 0xf0ae2, "dots": 0xf01d8,
    "sparkles": 0xf0674, "droplet": 0xf058c, "circle-dashed": 0xf0464, "arrows-shuffle": 0xf076e, "flame": 0xf0238,
    "stars": 0xf04ce, "lock-open": 0xf033e, "key": 0xf0341, "clock": 0xf051f, "typography": 0xf03eb, "message": 0xf0369,
    "bell": 0xf009c, "heart": 0xf05f6, "antenna": 0xf1119, "refresh": 0xf0450, "school": 0xf0474,
    "cog": 0xf0493, "tune": 0xf062e, "account": 0xf0004, "wallpaper": 0xf0e09, "water": 0xf058c, "blur": 0xf00b5
};
function g(name) {
    var cp = map[name];
    if (cp === undefined) cp = 0xf0ae2;
    return String.fromCodePoint(cp);
}
