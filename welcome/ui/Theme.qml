pragma Singleton
import QtQuick
import Quickshell

// The house look for Welcome: the riding deck's palette (from the engine), Peace Out's geometry and timing.
Singleton {
    id: t
    property var pal: ({
        bg: "#0b0d12", surface: "#161a22", fg: "#e8ecf4", muted: "#8b93a7", accent: "#38d9de", accent2: "#b669ff",
        good: "#45da72", warn: "#ffdf44", bad: "#ff4545",
        rainbow: ["#ff4545", "#ff922b", "#ffdf44", "#45da72", "#38d9de", "#5185ff", "#b669ff"]
    })
    readonly property color bg: pal.bg
    readonly property color surface: pal.surface
    readonly property color fg: pal.fg
    readonly property color muted: pal.muted
    readonly property color accent: pal.accent
    readonly property color accent2: pal.accent2
    readonly property color good: pal.good
    readonly property color warn: pal.warn
    readonly property color bad: pal.bad
    readonly property var rainbow: pal.rainbow && pal.rainbow.length ? pal.rainbow : [pal.accent, pal.accent2]
    readonly property color hot: "#ffffff"
    // small labels and help text on the glass: the deck's muted lifted toward fg so it holds 4.5:1 over plasma
    readonly property color label: mix(pal.muted, pal.fg, 0.3)

    // user settings from the hello screen
    property bool bigText: false
    property bool lessMotion: false
    property string guide: "lilbro"
    property string send: "full-send"
    readonly property bool calm: lessMotion || send !== "full-send"
    readonly property real ts: bigText ? 1.15 : 1.0

    // type
    readonly property string fontUi: "Inter"
    readonly property string fontHud: hud.status === FontLoader.Ready ? hud.name : "Inter"
    readonly property string fontGlyph: "Symbols Nerd Font Mono"
    property FontLoader hud: FontLoader { source: "file://" + Quickshell.env("WELCOME_DIR") + "/../bouncer/fonts/chakra-petch/ChakraPetch-Medium.ttf" }
    property FontLoader hudLight: FontLoader { source: "file://" + Quickshell.env("WELCOME_DIR") + "/../bouncer/fonts/chakra-petch/ChakraPetch-Regular.ttf" }

    // geometry (Peace Out: 45 degree chamfers, hairline double edges)
    readonly property int chamfer: 22
    readonly property int chamferSmall: 8
    readonly property int gap: 14
    readonly property int pad: 34

    // motion (Peace Out's spring: stiffness 320, damping 17 -> QML SpringAnimation spring ~ 3.4, damping ~ 0.24)
    readonly property real spring: calm ? 6.0 : 3.4
    readonly property real damping: calm ? 1.0 : 0.24
    readonly property int stagger: calm ? 0 : 35
    readonly property int fade: calm ? 120 : 220

    function rb(i) { return Qt.color(rainbow[((i % rainbow.length) + rainbow.length) % rainbow.length]) }
    function col(c) { return (typeof c === "string") ? Qt.color(c) : c }
    function alpha(c, a) { c = col(c); return Qt.rgba(c.r, c.g, c.b, a) }
    function mix(a, b, f) { a = col(a); b = col(b); return Qt.rgba(a.r + (b.r - a.r) * f, a.g + (b.g - a.g) * f, a.b + (b.b - a.b) * f, 1) }
    function asset(name) { return "file://" + Quickshell.env("WELCOME_DIR") + "/assets/" + name }
}
