import QtQuick
import qs

// Chords come from the current shortcut map. Fit the entire combination, including remaps.
Item {
    id: chord
    required property var caps
    property color hue: Theme.accent
    property real size: 40
    implicitHeight: size*2.35
    Row {
        id: row
        anchors.centerIn: parent
        spacing: chord.size*.33
        scale: Math.min(1, chord.width / Math.max(1,implicitWidth))
        Repeater {
            model: chord.caps
            Row {
                id: cap
                required property int index
                required property string modelData
                spacing: chord.size*.33
                Text {
                    visible: cap.index > 0
                    text: "+"; color: "#bfd0e6"; font.family: Theme.fontHud; font.pixelSize: chord.size*.72
                    anchors.verticalCenter: parent.verticalCenter
                }
                Rectangle {
                    width: Math.max(height, name.implicitWidth + chord.size*1.28)
                    height: chord.size*2.3; radius: chord.size*.4
                    color: "#050914"; border.color: Qt.alpha(chord.hue,.82); border.width: 1.6
                    Rectangle {
                        x: 3; y: 2; width: parent.width-6; height: parent.height-chord.size*.3
                        radius: chord.size*.32
                        border.color: Qt.alpha("#ffffff",.32)
                        gradient: Gradient {
                            GradientStop { position: 0; color: Theme.mix("#273146",chord.hue,.26) }
                            GradientStop { position: .22; color: "#232e44" }
                            GradientStop { position: 1; color: "#101626" }
                        }
                        Text {
                            id: name
                            anchors.centerIn: parent
                            text: cap.modelData
                            font.family: Theme.fontHud; font.pixelSize: chord.size; font.weight: Font.DemiBold
                            textFormat: Text.PlainText; color: "#f7faff"
                        }
                    }
                    Rectangle {
                        anchors.horizontalCenter: parent.horizontalCenter
                        y: parent.height - chord.size*.17; width: parent.width*.5; height: 2; color: chord.hue
                    }
                }
            }
        }
    }
}
