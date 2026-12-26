import QtQuick

// A wallpaper on a screen, drawn by the shell's own shader (tools/wallpaper-shader.py), so a fit and a change look the
// way they will. `from` and `to` are {image, width, height}: a loaded picture and its real size.
ShaderEffect {
    id: art
    property var from: null
    property var to: from
    property string fill: "crop"
    property string change: "fade"
    property real progress: 0
    // {x, y, width, height, scale} in the compositor's numbers. Span lays one picture over all of them.
    property var screen: ({x: 0, y: 0, width: 16, height: 9, scale: 1})
    property var screens: [screen]
    // The names follow the shell's own order (config_types.h).
    readonly property var effects: ["fade", "wipe", "disc", "stripes", "zoom", "honeycomb", "vortex", "pixel", "diamond", "golden", "melt", "crt"]
    readonly property var fills: ["center", "crop", "fit", "stretch", "repeat", "span"]
    visible: from?.image.status === Image.Ready && to?.image.status === Image.Ready
    fragmentShader: Qt.resolvedUrl("wallpaper.frag.qsb")
    property var u_source1: from?.image ?? null
    property var u_source2: to?.image ?? null
    property real u_imageWidth1: from?.width || 1
    property real u_imageHeight1: from?.height || 1
    property real u_imageWidth2: to?.width || 1
    property real u_imageHeight2: to?.height || 1
    property real effect: Math.max(0, effects.indexOf(change))
    property real u_fillMode: Math.max(0, fills.includes(fill) ? fills.indexOf(fill) : 1)
    property real u_progress: progress
    property real u_sourceKind1: 0
    property real u_sourceKind2: 0
    property color u_sourceColor1: "black"
    property color u_sourceColor2: "black"
    property color u_fillColor: "black"
    property real u_screenWidth: screen.width
    property real u_screenHeight: screen.height
    property real u_aspectRatio: screen.width / Math.max(1, screen.height)
    property real u_smoothness: .3
    property real u_direction: 0
    property real u_centerX: .5
    property real u_centerY: .5
    property real u_stripeCount: 12
    property real u_angle: 0
    property real u_cellSize: .05
    readonly property rect all: {
        const s = screens, x = Math.min(...s.map(o => o.x)), y = Math.min(...s.map(o => o.y))
        return Qt.rect(x, y, Math.max(...s.map(o => o.x + o.width / o.scale)) - x, Math.max(...s.map(o => o.y + o.height / o.scale)) - y)
    }
    property point u_spanOffset: Qt.point(screen.x - all.x, screen.y - all.y)
    property size u_spanMonitorSize: Qt.size(screen.width / screen.scale, screen.height / screen.scale)
    property size u_spanTotalSize: Qt.size(all.width, all.height)
}
