pragma Singleton
import QtQuick
import Quickshell
import "Glyphs.js" as G

Singleton {
    id: t
    property var setup: ({})
    readonly property var w: setup.words || ({})
    readonly property var pal: setup.palette || ({})
    readonly property color base: pal.bg || "#0b0d12"
    readonly property color glass: pal.surface || "#161a22"
    readonly property color ink: pal.fg || "#e8ecf4"
    readonly property color secondary: mix(pal.muted || "#8b93a7", ink, 0.38)
    readonly property color accent: pal.accent || "#38d9de"
    readonly property color second: pal.accent2 || "#b669ff"
    readonly property color bright: mix(accent, ink, 0.23)
    readonly property color good: pal.good || "#45da72"
    readonly property color amber: "#ffc26a"
    readonly property color hairline: alpha(ink, 0.13)
    readonly property var spectrum: pal.rainbow || [accent, second]
    readonly property string face: setup.face || "Inter"
    readonly property string digits: hud.status === FontLoader.Ready ? hud.name : face
    readonly property bool calm: setup.calm !== false
    property FontLoader hud: FontLoader {
        source: "file://" + Quickshell.env("HYPRBRO_ROOT") + "/bouncer/fonts/chakra-petch/ChakraPetch-Medium.ttf"
    }
    function glyph(icon) { return G.g(icon) }
    function alpha(color, a) {
        let c = Qt.color(color)
        return Qt.rgba(c.r, c.g, c.b, a)
    }
    function mix(a, b, n) {
        a = Qt.color(a)
        b = Qt.color(b)
        return Qt.rgba(a.r + n * (b.r - a.r), a.g + n * (b.g - a.g), a.b + n * (b.b - a.b), 1)
    }
    function size(v) {
        return v >= 1073741824 ? (v / 1073741824).toFixed(1) + " GiB"
             : v >= 1048576 ? (v / 1048576).toFixed(0) + " MiB" : Math.round(v / 1024) + " KiB"
    }
    function rate(v) {
        return v >= 1048576 ? (v / 1048576).toFixed(1) + " MiB/s"
             : v >= 1024 ? Math.round(v / 1024) + " KiB/s" : v + " B/s"
    }
}
