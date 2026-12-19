import QtQuick
import QtQuick.Controls

AbstractButton {
    id: card
    required property var entry
    property var stateData: ({})
    property color accent: "#66ebdd"
    property bool hero: false
    property bool big: false
    property bool condensed: false
    property bool isResult: false
    property bool changing: false
    property bool selected: false
    readonly property bool radio: entry.id === "wifi" || entry.id === "bluetooth"
    readonly property bool landscape: !hero && !big
    readonly property bool showIcon: !landscape || width >= 165
    readonly property string stateLine: stateData.label || (entry.id === "hardware" ? entry.detail : "Reading…")
    readonly property bool illuminated: radio ? stateData.on === true && stateData.connected === true :
        entry.id === "mixer" ? typeof stateData.level === "number" && stateData.level > 0 :
        big ? stateData.state === "warming" : true
    readonly property color ink: illuminated ? accent : "#8da5bf"
    signal setRadio(bool enabled)
    signal point()
    hoverEnabled: true
    focusPolicy: Qt.StrongFocus
    Accessible.name: entry.title + ", " + entry.detail + (hero || big ? ", " + stateLine : "")
    onHoveredChanged: if (hovered) point()
    onActiveFocusChanged: if (activeFocus) point()
    Keys.onReturnPressed: click()
    Keys.onEnterPressed: click()
    background: Glass {
        accent: card.ink; large: card.hero || card.big
        focused: card.visualFocus || card.selected
        lit: card.hovered || card.activeFocus || card.selected
    }
    contentItem: Item {
        SignalArt {
            id: symbol
            name: card.entry.id
            visible: card.showIcon
            poster: !card.landscape
            accent: card.accent
            active: card.illuminated
            crossed: card.radio && card.stateData.on === false
            level: card.stateData.level ?? -1
            x: card.landscape ? 11 : 7
            y: card.landscape ? (parent.height - height)/2 : 7
            height: card.landscape ? Math.min(39, parent.height * .64) :
                    Math.max(0, (card.big ? statusLabel.y - 6 : parent.height - 45)
                             - y - heading.height - sub.height - 6)
            width: card.landscape ? height : Math.max(0, parent.width - 14)
        }
        Text {
            id: heading
            text: card.entry.title; textFormat: Text.PlainText
            color: "#f3f7ff"
            font.family: "Inter"; font.weight: Font.DemiBold
            font.pixelSize: card.landscape ? (card.condensed ? 13 : 15) : (card.condensed ? 16 : 19)
            verticalAlignment: Text.AlignVCenter
            horizontalAlignment: card.landscape ? Text.AlignLeft : Text.AlignHCenter
            x: card.landscape ? (card.showIcon ? symbol.x + symbol.width + 10 : 12) : 6
            width: parent.width - x - (card.landscape ? 10 : 6)
            y: card.landscape ? (parent.height - height - sub.height - 4)/2 : symbol.y + symbol.height + 3
            elide: Text.ElideRight
        }
        Text {
            id: sub
            text: card.hero ? card.stateLine : card.entry.detail
            textFormat: Text.PlainText
            x: heading.x; width: heading.width
            y: heading.y + heading.height + 3
            font.family: "Inter"
            font.pixelSize: card.condensed ? 11 : 13
            color: card.hero && card.illuminated ? card.accent : "#bacbe0"
            horizontalAlignment: heading.horizontalAlignment; elide: Text.ElideRight
        }
        Rectangle {
            visible: card.landscape && !card.showIcon
            x: 5; y: 17; height: Math.max(0,parent.height-34); width: 2
            color: card.accent
        }
        ControlButton {
            id: switchBtn
            visible: card.hero && card.radio && typeof card.stateData.on === "boolean" && card.stateData.canChange !== false
            anchors.horizontalCenter: parent.horizontalCenter; anchors.bottom: parent.bottom
            anchors.bottomMargin: 7
            width: Math.min(parent.width - 16, 151); height: 32
            text: card.changing ? "Checking…" : card.stateData.on ? "Turn off" : "Turn on"
            textSize: card.condensed ? 11 : 12; accent: card.accent
            Accessible.name: text + " " + card.entry.title
            enabled: !card.changing
            onClicked: card.setRadio(!card.stateData.on)
        }
        Text {
            visible: card.hero && !switchBtn.visible
            anchors.horizontalCenter: parent.horizontalCenter; anchors.bottom: parent.bottom
            anchors.bottomMargin: 15; width: parent.width - 14
            text: (card.radio ? (card.entry.id === "wifi" ? "Networks" : "Devices") :
                   card.entry.id === "mixer" ? "Mix apps" : "View devices") + "  ›"
            horizontalAlignment: Text.AlignHCenter
            font.family: "Inter"; font.weight: Font.DemiBold; font.pixelSize: card.condensed ? 12 : 13
            elide: Text.ElideRight; color: card.accent
        }
        Text {
            id: statusLabel
            visible: card.big
            anchors.horizontalCenter: parent.horizontalCenter; anchors.bottom: parent.bottom
            anchors.bottomMargin: 12
            font.family: "Inter"; font.pixelSize: 12; color: card.illuminated ? card.accent : "#cadaec"
            text: card.stateLine
        }
    }
    ToolTip.visible: hovered && (heading.truncated || sub.truncated)
    ToolTip.delay: 350
    ToolTip.text: entry.title + " · " + entry.detail
}
