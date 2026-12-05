import QtQuick
import QtQuick.Shapes
import qs

// The town (chapter 1): the root at the top, a trunk line down the left, one row per neighborhood, and every
// top-level folder as a home with its glyph, path, nickname and a live fact. `focusId` is a home's id, "/" for the
// root or "*" for the whole town: that home lights up in place (no camera zoom, so nothing is ever cropped) and the
// rest dims. Everything is sized from the rectangle it gets: on a small or scaled screen (a 1920x1080 panel at 1.5
// is 1280x720 logical) the plaques drop the fact line, then the nickname, before anything is cut off.
Item {
    id: town
    property var mapData: null
    property string focusId: "*"
    property bool shown: false
    clip: true
    opacity: shown ? 1 : 0
    Behavior on opacity { NumberAnimation { duration: Theme.fade * 2 } }

    readonly property var districts: mapData ? mapData.districts : []
    readonly property int nRows: Math.max(1, districts.length)
    readonly property int maxHomes: {
        var m = 1;
        for (var i = 0; i < districts.length; i++) m = Math.max(m, districts[i].homes.length);
        return m;
    }
    // ---- geometry, all from width and height
    readonly property real u: Math.max(0.6, Math.min(1.35, Math.min(height / 860, width / 760))) * Theme.ts
    readonly property real rootH: Math.max(40, Math.min(86 * u, height * 0.11))
    readonly property real rowH: (height - rootH - 4) / nRows
    readonly property real labelH: Math.max(11, Math.min(17 * u, rowH * 0.22))
    readonly property real trunkX: 16 + 10 * u
    readonly property real leftX: trunkX + 18 + 10 * u
    readonly property real gap: Math.max(5, 9 * u)
    readonly property real plaqueW: Math.min(240 * u, (width - leftX - 10 - (maxHomes - 1) * gap) / maxHomes)
    readonly property real plaqueH: Math.max(26, Math.min(rowH - labelH - 6, 84 * u))
    // what a plaque can hold: 3 = path, nickname and fact; 2 = path and nickname; 1 = the path only
    readonly property int detail: plaqueH >= 64 && plaqueW >= 150 ? 3 : (plaqueH >= 40 ? 2 : 1)
    readonly property real pathPx: Math.max(10.5, Math.min(17, plaqueH * (detail === 1 ? 0.42 : detail === 2 ? 0.30 : 0.24), plaqueW * 0.11))
    readonly property real smallPx: Math.max(9, pathPx * 0.76)
    readonly property real glyphPx: Math.max(16, Math.min(40 * u, plaqueH - 14, plaqueW * 0.24))

    function lit(id) { return focusId === "*" || focusId === "" || focusId === id; }

    // the trunk
    Shape {
        anchors.fill: parent
        preferredRendererType: Shape.CurveRenderer
        ShapePath {
            strokeWidth: Math.max(1.5, 2.2 * town.u)
            strokeColor: Theme.alpha(Theme.fg, 0.35)
            fillColor: "transparent"
            startX: town.trunkX; startY: town.rootH * 0.66
            PathLine { x: town.trunkX; y: town.rootH + (town.nRows - 1) * town.rowH + town.labelH + 3 + town.plaqueH / 2 }
        }
    }
    // the root
    Row {
        x: town.trunkX - town.rootH * 0.22; y: town.rootH * 0.08
        height: town.rootH * 0.78
        spacing: 12 * town.u
        opacity: town.lit("/") ? 1 : 0.35
        Behavior on opacity { NumberAnimation { duration: Theme.fade } }
        Item {
            width: town.rootH * 0.44; height: parent.height
            Rectangle {
                anchors.centerIn: parent
                width: town.rootH * 0.4; height: width; rotation: 45
                color: Theme.alpha(Theme.bg, 0.9)
                border.color: Theme.hot; border.width: town.focusId === "/" ? 2.5 : 1.5
            }
            Text {
                anchors.centerIn: parent
                text: "/"
                color: Theme.hot
                font.family: Theme.fontMono; font.bold: true; font.pixelSize: town.rootH * 0.36
            }
        }
        Column {
            anchors.verticalCenter: parent.verticalCenter
            Text { text: "THE ROOT"; color: Theme.hot; font.family: Theme.fontHud; font.pixelSize: Math.max(11, 17 * town.u); font.letterSpacing: 4 * town.u }
            Text { text: "every path starts here"; color: Theme.label; font.family: Theme.fontUi; font.pixelSize: Math.max(10, 13 * town.u) }
        }
    }

    // the neighborhoods
    Repeater {
        model: town.districts
        delegate: Item {
            id: row
            required property var modelData
            required property int index
            readonly property color tint: Theme.rb(modelData.color || index)
            readonly property bool anyLit: {
                if (town.focusId === "*" || town.focusId === "") return true;
                for (var j = 0; j < modelData.homes.length; j++) if (modelData.homes[j].id === town.focusId) return true;
                return false;
            }
            readonly property real midY: town.labelH + 3 + town.plaqueH / 2
            x: 0; y: town.rootH + index * town.rowH
            width: town.width; height: town.rowH

            Shape {
                preferredRendererType: Shape.CurveRenderer
                ShapePath {
                    strokeWidth: Math.max(1.4, 2 * town.u)
                    strokeColor: Theme.alpha(row.tint, row.anyLit ? 0.85 : 0.3)
                    fillColor: "transparent"
                    startX: town.trunkX; startY: row.midY
                    PathLine { x: town.leftX; y: row.midY }
                }
            }
            Rectangle {
                x: town.trunkX - width / 2; y: row.midY - height / 2
                width: Math.max(7, 10 * town.u); height: width; rotation: 45
                color: row.anyLit ? row.tint : Theme.alpha(row.tint, 0.4)
            }
            Text {
                x: town.leftX; y: 0
                height: town.labelH
                verticalAlignment: Text.AlignVCenter
                text: (row.modelData.title || "").toUpperCase()
                color: row.anyLit ? row.tint : Theme.alpha(row.tint, 0.45)
                font.family: Theme.fontHud; font.pixelSize: Math.max(9.5, town.labelH * 0.78); font.letterSpacing: 3 * town.u
            }
            Repeater {
                model: row.modelData.homes
                delegate: Item {
                    id: home
                    required property var modelData
                    required property int index
                    readonly property bool isLit: town.lit(modelData.id)
                    readonly property bool hero: town.focusId === modelData.id
                    x: town.leftX + index * (town.plaqueW + town.gap)
                    y: town.labelH + 3
                    width: town.plaqueW; height: town.plaqueH
                    opacity: isLit ? 1 : 0.3
                    Behavior on opacity { NumberAnimation { duration: Theme.fade } }

                    // the lit home's neon halo (inside the row, so it never needs room outside the map)
                    Rectangle {
                        anchors.fill: parent; anchors.margins: -3
                        visible: home.hero
                        color: "transparent"
                        border.color: Theme.alpha(row.tint, 0.55); border.width: 3
                        radius: 2
                        SequentialAnimation on opacity {
                            running: home.hero && !Theme.less; loops: Animation.Infinite
                            NumberAnimation { to: 0.35; duration: 900; easing.type: Easing.InOutSine }
                            NumberAnimation { to: 1.0; duration: 900; easing.type: Easing.InOutSine }
                        }
                    }
                    Chamfer {
                        anchors.fill: parent
                        cut: Math.min(12 * town.u, town.plaqueH * 0.25)
                        inset: 3
                        edgeWidth: home.hero ? 2.4 : 1.2
                        fill: home.hero ? Theme.alpha(Theme.mix(Theme.bg, row.tint, 0.2), 0.94) : Theme.alpha(Theme.bg, 0.82)
                    }
                    Glyph {
                        id: glyph
                        name: home.modelData.glyph || "board"
                        color: row.tint
                        lit: home.isLit ? 1 : 0.4
                        x: Math.max(6, 10 * town.u); anchors.verticalCenter: parent.verticalCenter
                        width: town.glyphPx; height: width
                    }
                    Column {
                        anchors.left: glyph.right; anchors.leftMargin: Math.max(5, 9 * town.u)
                        anchors.right: parent.right; anchors.rightMargin: Math.max(4, 7 * town.u)
                        anchors.verticalCenter: parent.verticalCenter
                        spacing: 1
                        Text {
                            width: parent.width
                            text: home.modelData.path
                            color: Theme.hot
                            font.family: Theme.fontMono; font.bold: true
                            font.pixelSize: town.pathPx
                            fontSizeMode: Text.HorizontalFit; minimumPixelSize: Math.max(9, town.pathPx * 0.72)
                            elide: Text.ElideRight
                        }
                        Text {
                            width: parent.width
                            visible: town.detail >= 2
                            text: home.modelData.nick || ""
                            color: Theme.label
                            font.family: Theme.fontUi; font.pixelSize: town.smallPx
                            elide: Text.ElideRight
                        }
                        Text {
                            width: parent.width
                            visible: town.detail >= 3 && text.length > 0
                            text: home.modelData.fact || ""
                            color: Theme.mix(row.tint, Theme.hot, 0.35)
                            font.family: Theme.fontMono; font.pixelSize: town.smallPx * 0.95
                            elide: Text.ElideRight
                        }
                    }
                }
            }
        }
    }
}
