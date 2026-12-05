import QtQuick
import qs

// The anatomy card beside the practice terminal: the command in big type, each part colored by its role, then
// one line per part saying what it does. A badge says whether it only reads, changes things, or needs a password.
Item {
    id: a
    property var parts: []
    property string line: ""
    property string badge: ""
    property string bro: ""
    property string section: ""
    property bool shown: parts.length > 0
    readonly property real k: Math.max(0.75, Math.min(1.25, height / 860)) * Theme.ts
    opacity: shown ? 1 : 0
    Behavior on opacity { NumberAnimation { duration: Theme.fade } }

    readonly property var badges: ({
        reads: { text: "READS ONLY", col: Theme.good },
        changes: { text: "CHANGES THINGS · SHOWN, NOT RUN", col: Theme.warn },
        password: { text: "NEEDS YOUR PASSWORD · SHOWN, NOT RUN", col: Theme.bad },
        shown: { text: "SHOWN, NOT RUN", col: Theme.warn }
    })
    readonly property var rows: {
        var out = [], seen = {};
        for (var i = 0; i < parts.length; i++) {
            var p = parts[i];
            if ((p.role === "word" || p.role === "value") && (p.label === "what to work on" || p.label === "a number")) continue;
            if (seen[p.t + "|" + p.label]) continue;
            seen[p.t + "|" + p.label] = true;
            out.push(p);
        }
        return out;
    }

    Chamfer { width: parent.width; height: Math.min(a.height, col.implicitHeight + 60 * a.k); fill: Theme.alpha(Theme.bg, 0.86) }

    Column {
        id: col
        x: 30 * a.k; y: 28 * a.k
        width: parent.width - 60 * a.k
        spacing: 14 * a.k

        Text {
            text: (a.section || "the command").toUpperCase()
            color: Theme.accent
            font.family: Theme.fontHud; font.pixelSize: 14 * a.k; font.letterSpacing: 4 * a.k
        }
        Flow {
            width: parent.width
            spacing: 12 * a.k
            Repeater {
                model: a.parts
                delegate: Text {
                    required property var modelData
                    text: modelData.t
                    color: Theme.roleColor(modelData.role)
                    font.family: Theme.fontMono; font.bold: true
                    font.pixelSize: (a.line.length > 44 ? 21 : a.line.length > 28 ? 25 : 30) * a.k
                    style: Text.Outline; styleColor: Theme.alpha(Theme.roleColor(modelData.role), 0.25)
                }
            }
        }
        Row {
            visible: !!a.badges[a.badge]
            spacing: 10 * a.k
            Rectangle {
                width: 10 * a.k; height: 10 * a.k; rotation: 45; anchors.verticalCenter: parent.verticalCenter
                color: a.badges[a.badge] ? a.badges[a.badge].col : "transparent"
            }
            Text {
                text: a.badges[a.badge] ? a.badges[a.badge].text : ""
                color: a.badges[a.badge] ? a.badges[a.badge].col : Theme.fg
                font.family: Theme.fontHud; font.pixelSize: 14 * a.k; font.letterSpacing: 2.5 * a.k
            }
        }
        Rectangle { width: parent.width; height: 1; color: Theme.alpha(Theme.fg, 0.14) }
        Repeater {
            model: a.rows
            delegate: Item {
                required property var modelData
                width: col.width
                height: Math.max(tok.height, lab.height)
                Text {
                    id: tok
                    width: Math.min(implicitWidth, col.width * 0.42)
                    text: modelData.t
                    elide: Text.ElideRight
                    color: Theme.roleColor(modelData.role)
                    font.family: Theme.fontMono; font.bold: true; font.pixelSize: 17 * a.k
                }
                Column {
                    id: lab
                    x: Math.min(col.width * 0.44, Math.max(tok.width + 16 * a.k, col.width * 0.28))
                    width: col.width - x
                    Text {
                        width: parent.width
                        text: modelData.label
                        color: Theme.fg
                        font.family: Theme.fontUi; font.pixelSize: 16.5 * a.k
                        wrapMode: Text.WordWrap
                    }
                    Text {
                        text: Theme.roleName(modelData.role)
                        color: Theme.alpha(Theme.roleColor(modelData.role), 0.75)
                        font.family: Theme.fontHud; font.pixelSize: 11 * a.k; font.letterSpacing: 2 * a.k
                    }
                }
            }
        }
        Item { width: 1; height: 4 * a.k; visible: a.bro.length > 0 }
        Row {
            visible: a.bro.length > 0
            spacing: 10 * a.k
            Text { text: "THE BRO WAY"; color: Theme.label; font.family: Theme.fontHud; font.pixelSize: 13 * a.k; font.letterSpacing: 3 * a.k; anchors.verticalCenter: parent.verticalCenter }
            Text { text: a.bro; color: Theme.mix(Theme.accent, Theme.hot, 0.4); font.family: Theme.fontMono; font.bold: true; font.pixelSize: 18 * a.k }
        }
    }
}
