import QtQuick
import Quickshell.Io
import qs

// A read-only page of text in a dark inset: monospace, wrapped, selectable with the mouse or Shift+arrows, copied
// with Ctrl+C or "Copy all". The keyboard scrolls (arrows, Page Up/Down, Home/End). Copies are handed to wl-copy as
// well, so what you copied is still there after the dialog closes.
FocusScope {
    id: v
    property string text: ""
    property string label: "Text"
    readonly property int lines: text === "" ? 0 : text.split("\n").length - (text.endsWith("\n") ? 1 : 0)
    readonly property bool loaded: edit.text.length > 0 || text === ""
    signal copied()

    function copyAll() {
        edit.selectAll()
        put(edit.text)
    }
    function copySelection() {
        if (edit.selectedText !== "") put(edit.selectedText)
    }
    function put(value) {
        edit.copy()                       // Qt's clipboard, for as long as the dialog is open
        clip.payload = value
        clip.running = true               // wl-copy keeps serving it after the dialog closes
        v.copied()
    }
    function scrollBy(dy) {
        flick.contentY = Math.max(0, Math.min(flick.contentHeight - flick.height, flick.contentY + dy))
    }

    Process {
        id: clip
        property string payload: ""
        command: ["wl-copy", "--type", "text/plain;charset=utf-8"]
        stdinEnabled: true
        onStarted: { write(payload); stdinEnabled = false }
        onExited: { stdinEnabled = true; payload = "" }
    }

    Chamfer {
        anchors.fill: parent
        cut: 14
        rainbowEdge: false
        edge: edit.activeFocus ? Theme.accent : Theme.muted
        edgeOpacity: edit.activeFocus ? 0.55 : 0.3
        edgeWidth: 1
        fill: Theme.alpha(Theme.mix(Theme.bg, "#000000", 0.4), 0.74)
    }

    Flickable {
        id: flick
        anchors.fill: parent
        anchors.margins: 4
        anchors.leftMargin: 16
        anchors.rightMargin: 18
        clip: true
        contentWidth: width
        contentHeight: edit.contentHeight + 24
        boundsBehavior: Flickable.StopAtBounds
        flickableDirection: Flickable.VerticalFlick
        interactive: false                // the wheel scrolls; a drag selects text
        WheelHandler {
            acceptedDevices: PointerDevice.Mouse | PointerDevice.TouchPad
            onWheel: event => v.scrollBy(-(event.pixelDelta.y !== 0 ? event.pixelDelta.y : event.angleDelta.y / 120 * 3 * edit.lineHeight))
        }

        TextEdit {
            id: edit
            Accessible.role: Accessible.Document
            Accessible.name: v.label
            Accessible.readOnly: true
            y: 12
            width: flick.width
            focus: true
            readOnly: true
            selectByMouse: true
            selectByKeyboard: true
            persistentSelection: true
            textFormat: TextEdit.PlainText
            wrapMode: TextEdit.WrapAtWordBoundaryOrAnywhere
            font.family: Theme.fontMono
            font.pixelSize: 13
            color: Theme.mix(Theme.fg, Theme.muted, 0.12)
            selectionColor: Theme.alpha(Theme.accent, 0.42)
            selectedTextColor: Theme.hot
            readonly property real lineHeight: font.pixelSize * 1.45
            onCursorRectangleChanged: {
                const r = cursorRectangle
                if (r.y + y < flick.contentY) flick.contentY = Math.max(0, r.y + y - 8)
                else if (r.y + y + r.height > flick.contentY + flick.height)
                    flick.contentY = Math.min(flick.contentHeight - flick.height, r.y + y + r.height - flick.height + 8)
            }
            Keys.onPressed: event => {
                const page = flick.height - 3 * lineHeight
                const plain = !(event.modifiers & Qt.ShiftModifier)
                if (event.matches(StandardKey.Copy)) { v.copySelection(); event.accepted = true }
                else if (!plain) return
                else if (event.key === Qt.Key_Down) { v.scrollBy(2 * lineHeight); event.accepted = true }
                else if (event.key === Qt.Key_Up) { v.scrollBy(-2 * lineHeight); event.accepted = true }
                else if (event.key === Qt.Key_PageDown || event.key === Qt.Key_Space) { v.scrollBy(page); event.accepted = true }
                else if (event.key === Qt.Key_PageUp) { v.scrollBy(-page); event.accepted = true }
                else if (event.key === Qt.Key_Home) { flick.contentY = 0; event.accepted = true }
                else if (event.key === Qt.Key_End) { v.scrollBy(flick.contentHeight); event.accepted = true }
            }
        }
    }

    // the rail: a hairline track with a rainbow thumb, only when there is more than a page
    Item {
        id: rail
        visible: flick.contentHeight > flick.height + 1
        anchors.right: parent.right
        anchors.rightMargin: 6
        anchors.top: parent.top
        anchors.bottom: parent.bottom
        anchors.topMargin: 18
        anchors.bottomMargin: 18
        width: 4
        Rectangle { anchors.fill: parent; radius: 0; color: Theme.alpha(Theme.muted, 0.18) }
        Rectangle {
            id: thumb
            width: parent.width
            readonly property real share: Math.min(1, flick.height / Math.max(1, flick.contentHeight))
            height: Math.max(28, rail.height * share)
            y: (rail.height - height) * (flick.contentY / Math.max(1, flick.contentHeight - flick.height))
            gradient: Gradient {
                GradientStop { position: 0; color: Theme.rb(0) }
                GradientStop { position: 0.5; color: Theme.rb(Math.floor(Theme.rainbow.length / 2)) }
                GradientStop { position: 1; color: Theme.rb(Theme.rainbow.length - 1) }
            }
        }
        MouseArea {
            anchors.fill: parent
            anchors.margins: -6
            onPressed: mouse => drag(mouse.y)
            onPositionChanged: mouse => { if (pressed) drag(mouse.y) }
            function drag(y) {
                const f = Math.max(0, Math.min(1, (y - thumb.height / 2) / Math.max(1, rail.height - thumb.height)))
                flick.contentY = f * Math.max(0, flick.contentHeight - flick.height)
            }
        }
    }

    // Long text lands one frame after the card is on screen, so the window never waits on the layout.
    Timer {
        interval: 16
        running: v.text !== "" && edit.text === ""
        onTriggered: { edit.text = v.text; edit.cursorPosition = 0; flick.contentY = 0 }
    }
}
