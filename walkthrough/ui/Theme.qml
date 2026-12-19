pragma Singleton
import QtQuick
import Quickshell

// The tutorial's look: the riding deck's palette (from the director), Peace Out's geometry, Bouncer's type.
Singleton {
    id: t
    property var pal: ({
        bg: "#0b0d12", surface: "#161a22", fg: "#e8ecf4", muted: "#8b93a7", accent: "#38d9de", accent2: "#b669ff",
        good: "#45da72", warn: "#ffdf44", bad: "#ff4545",
        rainbow: ["#ff4545", "#ff922b", "#ffdf44", "#45da72", "#38d9de", "#5185ff", "#b669ff"]
    })
    property bool less: false
    readonly property bool calm: less      // the name Welcome's guide ring knows it by
    property bool big: false
    readonly property color bg: pal.bg || "#0b0d12"
    readonly property color fg: pal.fg || "#e8ecf4"
    readonly property color muted: pal.muted || "#8b93a7"
    readonly property color accent: pal.accent || "#38d9de"
    readonly property color accent2: pal.accent2 || "#b669ff"
    readonly property color good: pal.good || "#45da72"
    readonly property color warn: pal.warn || "#ffdf44"
    readonly property color bad: pal.bad || "#ff4545"
    readonly property var rainbow: pal.rainbow && pal.rainbow.length >= 3 ? pal.rainbow : [accent, accent2, good]
    readonly property color hot: "#ffffff"
    readonly property color label: mix(muted, fg, 0.35)
    readonly property real ts: big ? 1.15 : 1.0

    readonly property string root: Quickshell.env("HYPRBRO_ROOT") || ""
    readonly property string fontUi: "Inter"
    readonly property string fontMono: "JetBrains Mono"
    readonly property string fontHud: hud.status === FontLoader.Ready ? hud.name : "Inter"
    readonly property string fontDisplay: disp.status === FontLoader.Ready ? disp.name : fontHud
    property FontLoader hud: FontLoader { source: "file://" + t.root + "/bouncer/fonts/chakra-petch/ChakraPetch-Medium.ttf" }
    property FontLoader disp: FontLoader { source: "file://" + t.root + "/bouncer/fonts/michroma/Michroma-Regular.ttf" }
    readonly property string scanlines: "file://" + t.root + "/welcome/assets/scanlines.png"

    readonly property int chamfer: 22
    readonly property real spring: less ? 8.0 : 3.0
    readonly property real damping: less ? 1.0 : 0.28
    readonly property int fade: less ? 360 : 240
    readonly property int bars: less ? 380 : 620

    // roles of the anatomy card (and the text version): one color each
    function roleColor(role) {
        switch (role) {
        case "command": return accent;
        case "admin": return bad;
        case "option": return warn;
        case "file": case "path": return good;
        case "pipe": case "and": case "or": case "then": case "background": case "redirect": case "heredoc": return accent2;
        case "variable": case "subst": return rb(5);
        case "wildcard": return rb(1);
        default: return fg;
        }
    }
    function roleName(role) {
        switch (role) {
        case "command": return "command";
        case "admin": return "admin";
        case "option": return "option";
        case "file": return "file";
        case "path": return "place";
        case "pipe": return "pipe";
        case "and": case "or": case "then": return "chain";
        case "background": return "background";
        case "redirect": return "redirect";
        case "heredoc": return "script";
        case "variable": return "variable";
        case "subst": return "inner command";
        case "wildcard": return "pattern";
        case "quote": return "quoted";
        case "value": return "value";
        default: return "argument";
        }
    }
    function rb(i) { return Qt.color(rainbow[((i % rainbow.length) + rainbow.length) % rainbow.length]) }
    function col(c) { return (typeof c === "string") ? Qt.color(c) : c }
    function alpha(c, a) { c = col(c); return Qt.rgba(c.r, c.g, c.b, a) }
    function mix(a, b, f) { a = col(a); b = col(b); return Qt.rgba(a.r + (b.r - a.r) * f, a.g + (b.g - a.g) * f, a.b + (b.b - a.b) * f, 1) }
}
