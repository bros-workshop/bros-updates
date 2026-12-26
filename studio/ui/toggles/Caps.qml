import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Quickshell
import Quickshell.Io
import "../adaptive" as A

FocusScope {
    id: page
    signal backRequested()
    readonly property bool slim: width < 1000
    property bool reducedMotion: true
    readonly property var looks: [
        {id:"default",name:"Caps Lock",result:"ABC",hint:"Switch between uppercase and lowercase."},
        {id:"off",name:"Off",result:"abc",hint:"Pressing the key does nothing."},
        {id:"escape",name:"Escape",result:"Esc",hint:"Close a menu or cancel an action."}
    ]
    property var info: ({})
    property bool busy: true
    property string peek: ""
    readonly property string shown: available ? peek || info.choice || info.active : info.active || ""
    readonly property bool available: !!info.active && !["unavailable","locked","conflict","mixed","unverified"].includes(info.status)
    function label(id) {return (looks.find(x => x.id === id) || {}).name || "Unknown"}
    function send(data) {
        if (!worker.running || busy) return
        busy = true
        worker.write(JSON.stringify(data)+"\n")
    }
    function offline() {
        info = {status:"unavailable",note:"Couldn’t read your keyboard. Reopen Caps Lock to try again."}
        busy = false
    }
    function reply(s) {
        try { info = JSON.parse(s) } catch (e) { offline();return }
        busy = false
        if (info.token || info.undo) expires.restart()
        else expires.stop()
    }
    Timer { id: expires; interval: 60000; onTriggered: if (!page.busy) page.send({op:"read"}) }
    Process {
        id: worker
        command: ["python3","-IB",Quickshell.env("HYPRBRO_ROOT")+"/hardware/lib/caps.py","--json"]
        running: true; stdinEnabled:true
        onStarted: write(JSON.stringify({op:"read"})+"\n")
        stdout: SplitParser { onRead: data => page.reply(data) }
        onExited: page.offline()
    }
    component Keycap: Rectangle {
        id: cap
        property string text
        property string look: ""
        property bool first: false
        property bool on: false
        radius:8; border.width:look && look !== "off" ? 2 : 1
        border.color:look === "off" ? "#33485f" : look ? "#64efe3" : on ? "#5f8fa8" : "#3d5570"
        gradient:Gradient {
            GradientStop {position:0; color:cap.look === "off" ? "#111d2e" : cap.look ? "#1d5560" : "#22354d"}
            GradientStop {position:1; color:cap.look === "off" ? "#0b1624" : cap.look ? "#10303f" : "#13233a"}
        }
        Rectangle {x:6; y:3; width:parent.width-12; height:1; color:"#ffffff"; opacity:cap.look === "off" ? .06 : .22}
        // The light on the key itself.
        Rectangle {
            visible:cap.first; x:10; y:10; width:7; height:7; radius:4
            color:cap.look === "default" ? "#8dffcf" : "#2c4257"
            Rectangle {visible:cap.look === "default"; anchors.centerIn:parent; width:17; height:17; radius:9; color:"#8dffcf"; opacity:.22}
        }
        Text {
            anchors.centerIn:parent; text:cap.text; Accessible.ignored:true; font.family:"Inter"; font.weight:Font.DemiBold
            font.pixelSize:Math.min(cap.height*.36,cap.text.length > 1 ? cap.width*.27 : 40)
            color:cap.look === "off" ? "#5f768e" : cap.look || cap.on ? "#a8fff0" : "#d5e4f2"
        }
    }
    ColumnLayout {
        anchors.fill: parent; anchors.margins: page.slim ? 18 : 28; spacing:page.slim?14:18
        RowLayout {
            Layout.fillWidth:true; spacing:18
            ControlButton {text:"‹  Back";onClicked:page.backRequested()}
            Column {
                spacing:1
                Text {text:"Caps Lock";color:"#eef6ff";font.family:"Inter";font.pixelSize:25;font.bold:true; Accessible.role:Accessible.Heading; Accessible.name:text}
                Text {text:"Key behavior";color:"#a4bed9";font.family:"Inter";font.pixelSize:13; Accessible.role:Accessible.StaticText; Accessible.name:text}
            }
            Item {Layout.fillWidth:true}
            ControlButton { text:"Refresh";enabled:!page.busy && !page.info.token; onClicked:page.send({op:"read"}) }
        }
        // The home row, typing the way the choice makes it type.
        Item {
            id: board
            readonly property real unit: (width-2*edge+gap)/15
            readonly property int gap: page.slim ? 5 : 8
            readonly property int edge: page.slim ? 18 : 32
            readonly property real tall: Math.min(page.slim ? 62 : 104,unit*1.02-gap)
            Layout.fillWidth:true; Layout.preferredHeight:edge+tall+said.height+(page.slim?34:46)
            A.Prism {anchors.fill:parent; edge:"#9fb7ff"; side:"#5ee4ef"; body:"#081322"; beam:!!page.shown; rays:.4; calm:page.reducedMotion; answer:page.shown}
            Row {
                x:board.edge; y:board.edge; spacing:board.gap
                Repeater {
                    model:["caps","a","s","d","f","g","h","j","k","l",";","'","enter"]
                    Keycap {
                        required property string modelData
                        readonly property real wide: modelData === "caps" ? 1.75 : modelData === "enter" ? 2.25 : 1
                        width:board.unit*wide-board.gap; height:board.tall
                        first:modelData === "caps"; look:first ? page.shown : ""
                        text:first ? (page.shown === "escape" ? "Esc" : "Caps") : modelData === "enter" ? "Enter" : page.shown === "default" ? modelData.toUpperCase() : modelData
                        on:modelData.length === 1 && page.shown === "default"
                    }
                }
            }
            Column {
                id: said
                x:board.edge+2; y:board.edge+board.tall+(page.slim?14:22); width:parent.width-2*x; spacing:4
                A.Label {
                    width:parent.width; font.pixelSize:page.slim?20:26; font.weight:Font.DemiBold; color:"#ffffff"
                    text:page.shown ? page.label(page.shown) : page.busy ? "Reading your keyboard…" : "Your keyboard didn’t answer"
                }
                A.Label {
                    width:parent.width; font.pixelSize:page.slim?14:16; color:"#cbdef3"; visible:!!text
                    text:page.available && (page.peek || page.info.token) ? "Previewing   ·   In use  " + page.label(page.info.active) :
                         page.info.active ? "In use   ·   All keyboards" : ""
                }
            }
        }
        RowLayout {
            Layout.fillWidth:true;spacing:page.slim?10:14
            Repeater {
                model:page.looks
                AbstractButton {
                    id: pick
                    required property var modelData
                    readonly property bool inUse: page.info.active === modelData.id
                    readonly property bool chosen: (page.info.choice || page.info.active) === modelData.id
                    objectName: "caps-" + modelData.id
                    Layout.fillWidth:true;Layout.preferredWidth:1;Layout.preferredHeight:page.slim?176:196
                    enabled:page.available && !page.busy
                    hoverEnabled:enabled; focusPolicy:Qt.StrongFocus; padding:0
                    HoverHandler {cursorShape:Qt.PointingHandCursor}
                    Accessible.name:modelData.name + ". " + modelData.hint
                    Accessible.role:Accessible.RadioButton; Accessible.checkable:true; Accessible.checked:inUse
                    onHoveredChanged:page.peek = hovered ? modelData.id : ""
                    onVisualFocusChanged:page.peek = visualFocus ? modelData.id : ""
                    onClicked: page.send({op:"preview",choice:modelData.id})
                    Keys.onReturnPressed: click()
                    background: Item {
                        A.Prism {
                            anchors.fill:parent; edge:page.available?"#64efe3":"#8da5bf"; side:"#9fb7ff"; calm:page.reducedMotion
                            beam:pick.chosen || pick.hovered || pick.visualFocus; rays:pick.chosen ? .6 : .2
                            body:Qt.tint("#0a1626",Qt.alpha("#64efe3",pick.chosen?.12:pick.hovered?.07:0))
                        }
                        Rectangle {anchors.fill:parent; anchors.margins:-4; radius:8; color:"transparent"; border.color:"white"; border.width:pick.visualFocus?2:0}
                    }
                    contentItem: Item {
                        opacity:page.available ? 1 : .6
                        // The key, and what comes of it.
                        Row {
                            y:page.slim?22:26; anchors.horizontalCenter:parent.horizontalCenter; spacing:page.slim?10:16
                            Keycap {width:page.slim?82:112; height:page.slim?56:70; text:"Caps"; first:true; look:pick.modelData.id === "escape" ? "" : pick.modelData.id}
                            Text {text:"→"; Accessible.ignored:true; color:"#8fa9c2"; font.family:"Inter"; font.pixelSize:page.slim?20:26; anchors.verticalCenter:parent.verticalCenter}
                            Keycap {visible:pick.modelData.id === "escape"; width:page.slim?64:84; height:page.slim?56:70; text:"Esc"; first:true; look:"escape"}
                            Text {
                                visible:pick.modelData.id !== "escape"; text:pick.modelData.result; Accessible.ignored:true; anchors.verticalCenter:parent.verticalCenter
                                color:pick.modelData.id === "default" ? "#76fee6" : "#a9bfd2"; font.family:"Inter"; font.weight:Font.DemiBold; font.pixelSize:page.slim?28:36
                            }
                        }
                        Column {
                            anchors.bottom:parent.bottom; anchors.bottomMargin:page.slim?16:22; x:page.slim?24:14; width:parent.width-2*x; spacing:5
                            Text {
                                width:parent.width;text:(pick.inUse?"✓  ":"")+pick.modelData.name; Accessible.ignored:true
                                color:pick.chosen?"#7aeedd":"#eef6ff";font.family:"Inter";font.pixelSize:18;font.weight:Font.DemiBold;horizontalAlignment:Text.AlignHCenter
                            }
                            Text {
                                width:parent.width;text:pick.modelData.hint;color:"#c2d5e8";font.family:"Inter";font.pixelSize:page.slim?13:15; Accessible.ignored:true
                                wrapMode:Text.WordWrap;horizontalAlignment:Text.AlignHCenter
                            }
                        }
                    }
                }
            }
        }
        RowLayout {
            spacing:10
            Text {
                Layout.fillWidth:true
                text:page.info.note || (page.info.token ? "Keep "+page.label(page.info.choice)+" on all keyboards?" :
                     page.info.status==="applied" ? "Saved. You can undo this change for one minute." :
                     page.info.status==="undone" ? "Your earlier setting is back." : "Choose how this key works on all keyboards.")
                color:page.info.note?"#ffce92":"#bfcfe1";font.family:"Inter";font.pixelSize:14;wrapMode:Text.WordWrap;textFormat:Text.PlainText
                Accessible.role:Accessible.StaticText; Accessible.name:text; onTextChanged:if (text) Accessible.announce(text)
            }
            ControlButton {text:"Undo"; enabled:!!page.info.undo && !page.busy && !page.info.token;onClicked:page.send({op:"undo",token:page.info.undo})}
            ControlButton {text:"Cancel"; enabled:!!page.info.token && !page.busy;onClicked:page.send({op:"discard"})}
            ControlButton {text:"Keep"; emphasized:true; enabled:!!page.info.token && !page.busy;onClicked:page.send({op:"confirm",token:page.info.token})}
        }
        Item {Layout.fillHeight:true}
    }
}
