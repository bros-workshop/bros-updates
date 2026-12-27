import QtQuick
import ".."
import "Geometry.js" as Geometry

FocusScope {
    id: cal
    required property var target
    readonly property var initialBox: target.offer || target.startingEdges
    property var edges: initialBox ? Geometry.margins(target,initialBox) : Geometry.start(target)
    property int edge: 0
    property int editSeconds: 0
    property string note: target.offer ? "Check these saved edges before trying the fit."
                          : target.startingEdges ? "Based on another fit for this TV. Try, then Keep to save." : ""
    property bool ended: false
    readonly property var colors: ["#54f6ff","#c096ff","#ff77ae","#ffca65"]
    readonly property var names: ["Left","Top","Right","Bottom"]
    property bool trying: false
    readonly property var box: Geometry.rectangle(target,edges)
    readonly property real panelScale: Math.min(1.45,width/1130,height/650,(box.width-96)/584,(box.height-96)/326)
    readonly property color dim: "#bbd0e7"
    focus: true
    function pick(index) {
        if (ended || trying) return
        edge = index
        forceActiveFocus(Qt.MouseFocusReason)
    }
    function adjust(index, value) {
        if (ended || trying) return
        edge = index
        edges = Geometry.change(target,edges,index,value)
        note = ""
    }
    function reset() {
        if (ended || trying) return
        edges = Geometry.start(target)
        pick(0)
        note = "Back to the default edges."
    }
    signal tryFit()
    signal cancel()
    signal dismiss()
    Keys.priority: Keys.BeforeItem
    Keys.onPressed: event => {
        const key=event.key
        if(key===Qt.Key_Escape) {
            if (!event.isAutoRepeat) dismiss()
        } else if(trying || ended) return
        else if (key>=Qt.Key_1 && key<=Qt.Key_4) pick(key-Qt.Key_1)
        else if (key===Qt.Key_R && !editSeconds) reset()
        else if ([Qt.Key_Left,Qt.Key_Right,Qt.Key_Up,Qt.Key_Down].includes(key)) {
            const vertical = key===Qt.Key_Up || key===Qt.Key_Down
            const plus = key===Qt.Key_Right || key===Qt.Key_Down
            // Arrows along the other axis select the corresponding edge.
            if (vertical !== !!(edge%2)) pick((vertical?1:0)+(plus?2:0))
            else adjust(edge,edges[edge]+(plus?1:-1)*(edge>1?-1:1)*(event.modifiers & Qt.ShiftModifier?10:1))
        } else return
        event.accepted=true
    }

    Field { anchors.fill: parent; owner: cal; visible: !cal.trying }
    component Label: Ink {
        font.weight: Font.DemiBold
        pixels: 16
        maximumLineCount: 1
        elide: Text.ElideRight
    }
    component Action: Chip {
        height: 44
        size: 16
    }
    Item {
        id: panel
        visible: !cal.trying
        x: cal.box.x+(cal.box.width-width)/2
        y: cal.box.y+(cal.box.height-height)/2
        width: 584; height: 326
        scale: cal.panelScale
        Prism {
            anchors.fill: parent
            edge: cal.colors[cal.edge]
            side: "#9f8eff"; body: "#0b1526"; rays: .32; calm: true
        }
        Row {
            x: 32; y: 25; spacing: 18
            Item {
                width: 43; height: 50
                Rectangle {
                    width: 35; height: width; rotation:45; color: "#c096ff"
                    anchors.centerIn: parent
                }
                Label {
                    anchors.centerIn: parent
                    pixels:21; font.weight:Font.Black; color:"#0a1627"
                    text: cal.target.number
                }
            }
            Column {
                spacing: 1
                Label { text:"Fit to TV"; pixels: 27; font.weight:Font.Bold }
                Label { text:cal.target.label+"  ·  "+cal.target.port; color:cal.dim; pixels:14; width:270 }
            }
        }
        Column {
            anchors.right: parent.right; anchors.rightMargin:32
            y: 29; spacing:3
            Label { anchors.right: parent.right; text:"Visible area"; color:cal.dim; pixels:14 }
            Label { anchors.right:parent.right; text: cal.box.width+" × "+cal.box.height; mono:true; pixels:19 }
        }
        Rectangle { x:32; y:92; width:520; height:1; color:"#34475d" }
        Label { x:32; y:107; text:"Drag the edges until all four lines are just inside the TV."; pixels:17 }
        Row {
            x: 32; y: 145; spacing:8
            Repeater {
                model:4
                Chip {
                    id: pickButton
                    required property int index
                    objectName: "pick-"+index
                    width:124; height:72; padding:0
                    accent: cal.colors[index]
                    picked: cal.edge===index
                    text: cal.names[index]+" edge, "+cal.edges[index]+" pixels"
                    Accessible.role: Accessible.RadioButton
                    Accessible.checked: picked
                    onClicked: cal.pick(index)
                    contentItem: Item {
                        Row {
                            anchors.horizontalCenter: parent.horizontalCenter
                            y:10;spacing:5
                            Label { text: pickButton.index+1; color: pickButton.accent; mono:true; pixels:14 }
                            Label { text: cal.names[pickButton.index]; pixels:15; color:cal.dim }
                        }
                        Label {
                            y:33; anchors.horizontalCenter:parent.horizontalCenter
                            color:pickButton.picked?pickButton.accent:"white"
                            text:cal.edges[pickButton.index]+" px"; pixels:19; font.weight:Font.Bold
                        }
                    }
                }
            }
        }
        Label {
            x:32; y:229; width:520; pixels:15
            text: cal.note || (cal.editSeconds ? "1–4 select. Arrows move. Old fit returns in "+cal.editSeconds+" s."
                  : "1–4 select an edge. Arrows move it. Hold Shift for 10 px.")
            color:cal.note?"#ffe08a":cal.dim
        }
        Row {
            x:32; y:263; spacing:10
            Action { objectName:"cancel"; text:"Cancel"; onClicked:cal.cancel() }
            Action { objectName:"reset"; visible:!cal.editSeconds; text:"Reset"; onClicked:cal.reset() }
        }
        Action {
            anchors.right: parent.right; anchors.rightMargin: 32; y:263
            objectName:"try"; primary:true; text:"Try desktop fit"; width:158
            onClicked:cal.tryFit()
        }
    }
}
