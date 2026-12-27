import QtQuick

Item {
    id: game
    required property real k
    Repeater {
        model: 4
        Item {
            required property int index
            width: Math.round(25*game.k); height: width
            x: index%2 ? game.width-width : 0
            y: index>1 ? game.height-height : 0
            Rectangle {
                width: parent.width; height: Math.max(2,Math.round(3*game.k))
                y: parent.index>1 ? parent.height-height : 0; color:"white"
            }
            Rectangle {
                height: parent.height; width: Math.max(2,Math.round(3*game.k))
                x: parent.index%2 ? parent.width-width : 0; color:"white"
            }
        }
    }
}
