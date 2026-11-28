import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

ApplicationWindow {
    id: page
    width: 780
    height: 540
    visible: true
    title: "BrOS installer"
    color: "#131521"
    ColumnLayout {
        anchors.fill: parent
        anchors.margins: 36
        spacing: 18
        Label { text: "BrOS"; color: "#8ff4dd"; font.pixelSize: 24 }
        Label { text: "Your drives"; color: "#fff"; font.pixelSize: 42 }
        Label {
            text: "This build previews the disks BrOS can see. Setup ends here, and your files stay in place."
            color: "#ccd0df"; wrapMode: Text.Wrap; Layout.fillWidth: true
        }
        ScrollView {
            Layout.fillWidth: true
            Layout.fillHeight: true
            TextArea {
                readOnly: true
                text: Qt.application.arguments[Qt.application.arguments.length - 1]
                color: "#e2efff"; font.family: "monospace"; wrapMode: TextEdit.Wrap
                background: Rectangle { color: "#202536"; radius: 8 }
            }
        }
        Button { text: "Close preview"; onClicked: page.close() }
    }
}
