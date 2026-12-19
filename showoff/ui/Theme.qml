pragma Singleton
import QtQuick
import Quickshell

// The show's look: the palette of the deck on stage (the reel changes it), Peace Out's geometry, Bouncer's type.
Singleton {
    id: t
    property var pal: ({
        bg: "#0b0d12", surface: "#161a22", fg: "#e8ecf4", muted: "#8b93a7", accent: "#38d9de", accent2: "#b669ff",
        good: "#45da72", warn: "#ffdf44", bad: "#ff4545",
        rainbow: ["#ff4545", "#ff922b", "#ffdf44", "#45da72", "#38d9de", "#5185ff", "#b669ff"]
    })
    readonly property color bg: pal.bg || "#0b0d12"
    readonly property color surface: pal.surface || "#161a22"
    readonly property color fg: pal.fg || "#e8ecf4"
    readonly property color muted: pal.muted || "#8b93a7"
    readonly property color accent: pal.accent || "#38d9de"
    readonly property color accent2: pal.accent2 || "#b669ff"
    readonly property color good: pal.good || "#45da72"
    readonly property var rainbow: pal.rainbow && pal.rainbow.length >= 2 ? pal.rainbow : [accent, accent2]
    readonly property color hot: "#ffffff"
    readonly property color label: mix(muted, fg, 0.35)

    property bool less: Quickshell.env("SHOWOFF_MOTION") === "less"
    readonly property bool calm: less
    property bool chill: Quickshell.env("SHOWOFF_CHILL") === "1"

    readonly property string root: Quickshell.env("HYPRBRO_ROOT") || ""
    readonly property string fontUi: "Inter"
    readonly property string fontMono: "JetBrains Mono"
    readonly property string fontHud: hud.status === FontLoader.Ready ? hud.name : "Inter"
    readonly property string fontDisplay: disp.status === FontLoader.Ready ? disp.name : fontHud
    property FontLoader hud: FontLoader { source: "file://" + t.root + "/bouncer/fonts/chakra-petch/ChakraPetch-Medium.ttf" }
    property FontLoader disp: FontLoader { source: "file://" + t.root + "/bouncer/fonts/michroma/Michroma-Regular.ttf" }
    readonly property string scanlines: "file://" + t.root + "/welcome/assets/scanlines.png"

    // Peace Out geometry: 45 degree chamfers, hairline double edges
    readonly property int chamfer: 22
    // Peace Out's spring (stiffness 320, damping 17)
    readonly property real spring: less ? 8.0 : 3.4
    readonly property real damping: less ? 1.0 : 0.26
    readonly property int fade: less ? 420 : 260

    function rb(i) { return Qt.color(rainbow[((i % rainbow.length) + rainbow.length) % rainbow.length]) }
    function col(c) { return (typeof c === "string") ? Qt.color(c) : c }
    function alpha(c, a) { c = col(c); return Qt.rgba(c.r, c.g, c.b, a) }
    function mix(a, b, f) { a = col(a); b = col(b); return Qt.rgba(a.r + (b.r - a.r) * f, a.g + (b.g - a.g) * f, a.b + (b.b - a.b) * f, 1) }
    function url(p) { return p ? (p.indexOf("file://") === 0 ? p : "file://" + p) : "" }
}
