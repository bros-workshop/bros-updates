pragma Singleton
import QtQuick
import Quickshell

// The house look for Pipe Up: the riding deck's palette (sent by the caller with each request), Peace Out's
// geometry (45 degree chamfers, hairline double edges) and its spring.
Singleton {
    id: t
    property var pal: ({
        bg: "#0b0d12", surface: "#161a22", fg: "#e8ecf4", muted: "#8b93a7", accent: "#38d9de", accent2: "#b669ff",
        good: "#45da72", warn: "#ffdf44", bad: "#ff4545",
        rainbow: ["#ff4545", "#ff922b", "#ffdf44", "#45da72", "#38d9de", "#5185ff", "#b669ff"]
    })
    property string root: ""
    property string face: "Inter"
    property bool calm: false

    readonly property color bg: pal.bg
    readonly property color surface: pal.surface
    readonly property color fg: pal.fg
    readonly property color muted: pal.muted
    readonly property color accent: pal.accent
    readonly property color accent2: pal.accent2
    readonly property color warn: pal.warn
    readonly property color bad: pal.bad
    readonly property var rainbow: pal.rainbow && pal.rainbow.length ? pal.rainbow : [pal.accent, pal.accent2]
    readonly property color hot: "#ffffff"
    // small text on the glass: the deck's muted lifted toward fg so it holds contrast over any wallpaper
    readonly property color label: mix(pal.muted, pal.fg, 0.35)

    readonly property string fontUi: face
    readonly property string fontHud: hud.status === FontLoader.Ready ? hud.name : face
    readonly property string fontMono: "JetBrains Mono"
    readonly property string fontGlyph: "Symbols Nerd Font Mono"
    property FontLoader hud: FontLoader {
        source: t.root ? "file://" + t.root + "/bouncer/fonts/chakra-petch/ChakraPetch-Medium.ttf" : ""
    }

    readonly property int chamfer: 22
    readonly property int pad: 30

    // Peace Out's spring (stiffness 320, damping 17); calm (less motion) settles without overshoot
    readonly property real spring: calm ? 6.0 : 3.4
    readonly property real damping: calm ? 1.0 : 0.26
    readonly property int fade: calm ? 90 : 180

    function rb(i) { return Qt.color(rainbow[((i % rainbow.length) + rainbow.length) % rainbow.length]) }
    function col(c) { return (typeof c === "string") ? Qt.color(c) : c }
    function alpha(c, a) { c = col(c); return Qt.rgba(c.r, c.g, c.b, a) }
    function mix(a, b, f) { a = col(a); b = col(b); return Qt.rgba(a.r + (b.r - a.r) * f, a.g + (b.g - a.g) * f, a.b + (b.b - a.b) * f, 1) }
    function asset(name) { return root ? "file://" + root + "/pipeup/assets/" + name : "" }
}
