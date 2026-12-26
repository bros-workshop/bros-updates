import QtQuick

// The panels of a set in the order of the desktops. Drag one, or hold Ctrl and use the arrow keys, to give it another
// desktop.
Item {
    id: order
    required property var stage
    property var list: []
    property string mode: stage.mode
    property int pointed: -1
    signal moved(var list)
    // The new order shows at once, and until the setting has it.
    property var asked: null
    readonly property var shown: asked || list
    readonly property int gap: mode === "continuation" ? 2 : 8
    height: Math.floor(wide / stage.shape)
    // As large as the room lets every panel be.
    property real room: 100
    readonly property real wide: Math.floor(Math.min((width + gap) / Math.max(1, shown.length) - gap, room * stage.shape))
    property int held: -1
    property int over: -1
    readonly property string now: list.map(p => p.file).join("\n")
    onNowChanged: asked = null

    function place(i) {
        if (held < 0) return i
        if (i === held) return over
        if (held < i && i <= over) return i - 1
        return over <= i && i < held ? i + 1 : i
    }
    function move(from, to) {
        if (to < 0 || to >= shown.length || to === from) return
        const next = shown.slice()
        next.splice(to, 0, next.splice(from, 1)[0])
        asked = next
        moved(next.map(p => p.file))
    }
    Repeater {
        id: panels
        model: order.shown.length
        FocusScope {
            id: slot
            required property int index
            activeFocusOnTab: true
            z: drag.active ? 2 : 0
            x: drag.active ? Math.max(0, Math.min(order.shown.length - 1, index + drag.activeTranslation.x / (order.wide + order.gap))) * (order.wide + order.gap)
                : order.place(index) * (order.wide + order.gap)
            width: order.wide; height: Math.floor(order.wide / order.stage.shape)
            scale: drag.active ? 1.03 : 1
            Accessible.role: Accessible.ListItem
            Accessible.name: "Panel on desktop " + order.stage.desktopsOf(index, order.shown.length).join(" and ")
            Behavior on x { enabled: order.held >= 0 && !drag.active; NumberAnimation { duration: 140; easing.type: Easing.OutCubic } }
            Keys.onPressed: event => {
                const by = event.key === Qt.Key_Left ? -1 : event.key === Qt.Key_Right ? 1 : 0, to = index + by
                if (!by || to < 0 || to >= order.shown.length) return
                if (event.modifiers & Qt.ControlModifier) order.move(index, to)
                panels.itemAt(to).forceActiveFocus(Qt.TabFocusReason)
                event.accepted = true
            }
            Panel {
                anchors.fill: parent
                stage: order.stage; what: order.shown[slot.index] || null
                at: order.place(slot.index); count: order.shown.length
                picked: at === order.stage.panelOn(order.stage.screen.desktop || 1, count)
            }
            // The handle.
            Rectangle {
                anchors { right: parent.right; top: parent.top; margins: 5 }
                width: 24; height: 20; radius: 5; color: pointer.hovered || drag.active ? "#ee203249" : "#d9091422"
                Text { anchors.centerIn: parent; text: "⠿"; color: "#ecf8ff"; font.pixelSize: 15 }
            }
            Rectangle { visible: slot.activeFocus; anchors.fill: parent; color: "transparent"; border.width: 2; border.color: "white" }
            HoverHandler {
                id: pointer
                onHoveredChanged: order.pointed = hovered ? slot.index : order.pointed === slot.index ? -1 : order.pointed
                cursorShape: drag.active ? Qt.ClosedHandCursor : Qt.OpenHandCursor
            }
            DragHandler {
                id: drag
                target: null; yAxis.enabled: false
                onActiveTranslationChanged: if (active) order.over = Math.max(0, Math.min(order.shown.length - 1, Math.round(slot.index + activeTranslation.x / (order.wide + order.gap))))
                onActiveChanged: {
                    if (active) { order.held = order.over = slot.index; return }
                    const from = order.held, to = order.over
                    order.held = order.over = -1
                    order.move(from, to)
                }
            }
        }
    }
}
