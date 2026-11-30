import QtQuick
import qs

// Stills on a glass card, one after another with a crossfade: what less motion shows instead of the moving acts
// (the components' own renders, shipped in welcome/assets).
Item {
    id: g
    property var items: []
    property int idx: 0
    property real every: 2.6
    visible: opacity > 0
    opacity: 0
    Behavior on opacity { NumberAnimation { duration: Theme.fade } }

    function start(list, secs) { items = list || []; idx = 0; every = secs || 2.6; a.source = items.length ? Theme.url(items[0].src) : ""; a.opacity = 1; b.opacity = 0; opacity = 1; step.restart() }
    function stop() { opacity = 0; step.stop() }

    Timer {
        id: step
        interval: g.every * 1000; repeat: true
        onTriggered: {
            if (g.idx + 1 >= g.items.length) { stop(); return; }
            g.idx += 1;
            var top = a.opacity > 0.5 ? b : a, bottom = top === a ? b : a;
            top.source = Theme.url(g.items[g.idx].src);
            top.opacity = 1; bottom.opacity = 0;
        }
    }
    Chamfer { anchors.fill: parent; anchors.margins: -14; fill: Theme.alpha(Theme.bg, 0.86) }
    Item {
        anchors.fill: parent
        clip: true
        Image { id: a; anchors.fill: parent; fillMode: Image.PreserveAspectFit; asynchronous: true; opacity: 0
                Behavior on opacity { NumberAnimation { duration: 600 } } }
        Image { id: b; anchors.fill: parent; fillMode: Image.PreserveAspectFit; asynchronous: true; opacity: 0
                Behavior on opacity { NumberAnimation { duration: 600 } } }
    }
    Row {
        anchors.bottom: parent.top; anchors.bottomMargin: 26; anchors.horizontalCenter: parent.horizontalCenter
        spacing: 22
        Repeater {
            model: g.items
            Text {
                text: modelData.label
                color: index === g.idx ? Theme.hot : Theme.label
                font.family: Theme.fontHud; font.pixelSize: 16; font.letterSpacing: 2
                Behavior on color { ColorAnimation { duration: 300 } }
            }
        }
    }
}
