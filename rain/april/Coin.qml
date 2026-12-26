import QtQuick

Rectangle {
    radius: width / 2; color: "#ffcf33"; border.color: "#c98a00"; border.width: Math.max(1.5, width * .08)
    Rectangle { anchors.centerIn: parent; width: parent.width * .62; height: width; radius: width / 2; color: "transparent"; border.color: "#fff1b0"; border.width: Math.max(1, width * .09) }
}
