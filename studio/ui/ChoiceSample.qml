import QtQuick
import QtQuick.Layouts
import "Glyphs.js" as G
import "Nav.js" as Nav

ColumnLayout {
    id: sample
    required property var studio
    required property string caption
    spacing: 9
    readonly property var swatch: studio.preview.swatch
    readonly property var colors: {
        if (swatch === "rainbow") return studio.palette.rainbow || [studio.accent];
        if (swatch === "heat") return ["#ff4519", "#ff9830", "#ffeab6"];
        if (swatch === "accent") return [studio.accent];
        if (typeof swatch === "string" && /^#[a-fA-F0-9]{6}$/.test(swatch)) return [swatch];
        if (Array.isArray(swatch)) return swatch;
        return [];
    }
    Row {
        visible: sample.colors.length > 0
        Layout.alignment: Qt.AlignHCenter
        spacing: 2
        Repeater {
            model: sample.colors
            Rectangle {
                required property var modelData
                width: Math.min(56, sample.width / Math.max(2, sample.colors.length+1))
                height: 54
                radius: 3
                color: modelData
            }
        }
    }
    Text {
        visible: !sample.colors.length
        Layout.alignment: Qt.AlignHCenter
        text: G.g(studio.preview.glyph || Nav.info(studio.page)[3])
        font.family: "Symbols Nerd Font Mono"
        font.pixelSize: 38
        color: studio.accent
    }
    Text { Accessible.role: Accessible.StaticText; Accessible.name: text
        Layout.fillWidth: true
        horizontalAlignment: Text.AlignHCenter
        wrapMode: Text.Wrap
        text: sample.caption
        color: studio.ink
        font.family: studio.face
        font.pixelSize: 18
    }
    Text { Accessible.role: Accessible.StaticText; Accessible.name: text
        Layout.fillWidth: true
        horizontalAlignment: Text.AlignHCenter
        wrapMode: Text.Wrap
        maximumLineCount: 3
        elide: Text.ElideRight
        text: studio.shown.help || studio.option.help || ""
        visible: !!text && text !== sample.caption
        color: studio.dim
        font.family: studio.face
        font.pixelSize: 13
    }
}
