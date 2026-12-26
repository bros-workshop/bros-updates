import QtQuick
import QtQuick.Shapes
import qs

// The masked field. Every character typed or pasted becomes a gem in the deck's rainbow that springs into the slot
// (a paste sweeps in left to right); the count on the right says how many arrived, never what they are. Holding the
// eye (mouse, or Space while the eye has focus) shows the text; letting go hides it again.
//
// Under the gems is an ordinary TextInput in password echo mode with transparent ink, so input methods, copy and
// undo all see a password field. Nothing here logs, stores or copies the text; the dialog reads it once on accept and
// then calls clear().
FocusScope {
    id: f
    readonly property string text: input.text
    property bool wrong: false
    property string label: "Password"
    readonly property bool revealed: eye.held
    signal submit()
    implicitHeight: slot.implicitHeight
    readonly property real pitch: 11
    property int settled: 0            // gems present before the latest change (a paste sweeps from here)

    function nudge() { slot.nudge() }
    function clear() {
        input.echoMode = TextInput.Password
        input.text = ""
        input.clear()
        gems.clear()
    }

    ListModel { id: gems }
    Connections {
        target: input
        function onTextChanged() {
            const n = input.text.length
            while (gems.count > n) gems.remove(gems.count - 1)
            while (gems.count < n) gems.append({})
            Qt.callLater(() => { f.settled = gems.count })
        }
    }

    Slot {
        id: slot
        anchors.fill: parent
        lit: input.activeFocus || eye.activeFocus
        wrong: f.wrong

        Item {
            id: area
            anchors.left: parent.left
            anchors.right: count.left
            anchors.rightMargin: 10
            anchors.top: parent.top
            anchors.bottom: parent.bottom
            clip: true

            TextInput {
                id: input
                anchors.fill: parent
                verticalAlignment: TextInput.AlignVCenter
                focus: true
                Accessible.role: Accessible.EditableText
                Accessible.passwordEdit: true
                Accessible.name: f.label
                Accessible.description: f.label      // Qt never passes on a password box's name, only this
                echoMode: f.revealed ? TextInput.Normal : TextInput.Password
                passwordMaskDelay: 0
                font.family: Theme.fontMono
                font.pixelSize: 15
                color: f.revealed ? Theme.fg : "transparent"
                selectionColor: f.revealed ? Theme.alpha(Theme.accent, 0.45) : "transparent"
                selectedTextColor: f.revealed ? Theme.hot : "transparent"
                cursorVisible: f.revealed && activeFocus
                selectByMouse: f.revealed
                maximumLength: 4096
                inputMethodHints: Qt.ImhHiddenText | Qt.ImhSensitiveData | Qt.ImhNoPredictiveText | Qt.ImhNoAutoUppercase
                cursorDelegate: Rectangle { width: 2; color: Theme.mix(Theme.accent, Theme.hot, 0.4); visible: f.revealed }
                Keys.onReturnPressed: f.submit()
                Keys.onEnterPressed: f.submit()
            }

            Item {
                id: strip
                visible: !f.revealed
                height: parent.height
                width: gems.count * f.pitch
                readonly property real caretX: input.cursorPosition * f.pitch
                readonly property real endX: Math.min(0, area.width - 14 - width)
                x: Math.max(endX, Math.min(0, 10 - caretX))
                Behavior on x { NumberAnimation { duration: Theme.calm ? 0 : 140; easing.type: Easing.OutCubic } }

                Repeater {
                    model: gems
                    delegate: Item {
                        id: gem
                        required property int index
                        readonly property bool picked: input.selectionStart !== input.selectionEnd
                                                       && index >= input.selectionStart && index < input.selectionEnd
                        x: index * f.pitch
                        width: f.pitch; height: strip.height
                        scale: 0
                        Rectangle {          // halo
                            anchors.centerIn: parent
                            width: 13; height: 13; rotation: 45; radius: 2
                            color: Theme.alpha(Theme.rb(gem.index), gem.picked ? 0.55 : 0.22)
                        }
                        Rectangle {          // the gem
                            anchors.centerIn: parent
                            width: 7.5; height: 7.5; rotation: 45
                            color: gem.picked ? Theme.hot : Theme.rb(gem.index)
                            Rectangle {      // white-hot core
                                anchors.centerIn: parent
                                width: 2.6; height: 2.6
                                color: Theme.alpha(Theme.hot, 0.85)
                            }
                        }
                        SpringAnimation on scale {
                            id: pop
                            running: false
                            to: 1; spring: Theme.spring; damping: Theme.damping; epsilon: 0.005
                        }
                        Timer {
                            interval: Theme.calm ? 1 : Math.min(Math.max(0, gem.index - f.settled) * 7, 420) + 1
                            running: true
                            onTriggered: { if (Theme.calm) gem.scale = 1; else pop.start() }
                        }
                    }
                }
                Rectangle {          // the caret, between gems
                    visible: input.activeFocus
                    x: strip.caretX - 1
                    anchors.verticalCenter: parent.verticalCenter
                    width: 2; height: 22
                    color: Theme.mix(Theme.accent, Theme.hot, 0.4)
                    SequentialAnimation on opacity {
                        running: !Theme.calm && input.activeFocus; loops: Animation.Infinite
                        NumberAnimation { to: 0.15; duration: 520; easing.type: Easing.InOutSine }
                        NumberAnimation { to: 1; duration: 520; easing.type: Easing.InOutSine }
                    }
                }
            }
            // the gems that scrolled out on the left fade into the slot instead of being cut
            Rectangle {
                visible: !f.revealed && strip.x < 0
                width: 34; height: parent.height
                gradient: Gradient {
                    orientation: Gradient.Horizontal
                    GradientStop { position: 0; color: Theme.alpha(Theme.mix(Theme.bg, "#000000", 0.35), 0.95) }
                    GradientStop { position: 1; color: "transparent" }
                }
            }
        }

        Text {
            id: count
            anchors.right: eye.left
            anchors.rightMargin: 10
            anchors.verticalCenter: parent.verticalCenter
            text: gems.count
            visible: gems.count > 0
            font.family: Theme.fontHud
            font.pixelSize: 13
            color: Theme.label
        }

        FocusScope {
            id: eye
            anchors.right: parent.right
            anchors.verticalCenter: parent.verticalCenter
            width: 38; height: 34
            activeFocusOnTab: true
            Accessible.role: Accessible.Button
            Accessible.name: "Hold to show what you typed"
            Accessible.checkable: held
            Accessible.checked: held
            property bool keyHeld: false
            readonly property bool held: hold.pressed || keyHeld
            onActiveFocusChanged: if (!activeFocus) keyHeld = false
            Keys.onPressed: event => {
                if (event.key === Qt.Key_Space) { if (!event.isAutoRepeat) eye.keyHeld = true; event.accepted = true }
            }
            Keys.onReleased: event => {
                if (event.key === Qt.Key_Space) { if (!event.isAutoRepeat) eye.keyHeld = false; event.accepted = true }
            }
            Chamfer {
                anchors.fill: parent
                cut: 8
                rainbowEdge: false
                edge: eye.held ? Theme.accent : Theme.muted
                edgeOpacity: eye.held || eye.activeFocus || hold.containsMouse ? 0.9 : 0.0
                edgeWidth: 1
                doubleEdge: eye.activeFocus
                inset: 3
                fill: eye.held ? Theme.alpha(Theme.accent, 0.22) : "transparent"
            }
            Shape {
                id: glyph
                anchors.centerIn: parent
                width: 20; height: 12
                preferredRendererType: Shape.CurveRenderer
                readonly property color ink: eye.held ? Theme.hot : (hold.containsMouse || eye.activeFocus ? Theme.fg : Theme.label)
                ShapePath {
                    strokeWidth: 1.6; strokeColor: glyph.ink; fillColor: "transparent"
                    startX: 0; startY: 6
                    PathQuad { x: 20; y: 6; controlX: 10; controlY: -4 }
                    PathQuad { x: 0; y: 6; controlX: 10; controlY: 16 }
                }
                Rectangle {
                    anchors.centerIn: parent
                    width: 6; height: 6; radius: 3
                    color: eye.held ? Theme.accent : "transparent"
                    border.width: 1.6; border.color: glyph.ink
                }
            }
            MouseArea {
                id: hold
                anchors.fill: parent
                hoverEnabled: true
                cursorShape: Qt.PointingHandCursor
                onReleased: input.forceActiveFocus()
            }
        }
    }
}
