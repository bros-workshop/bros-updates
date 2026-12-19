import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Quickshell
import Quickshell.Io

FocusScope {
    id: page
    signal backRequested()
    readonly property bool slim: width < 870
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
    ColumnLayout {
        anchors.fill: parent; anchors.margins: page.slim ? 18 : 28; spacing:14
        RowLayout {
            Layout.fillWidth:true; spacing:18
            ControlButton {text:"‹  Back";onClicked:page.backRequested()}
            Column {
                spacing:1
                Text {text:"Caps Lock";color:"#eef6ff";font.family:"Inter";font.pixelSize:25;font.bold:true}
                Text {text:"Key behavior";color:"#a4bed9";font.family:"Inter";font.pixelSize:13}
            }
            Item {Layout.fillWidth:true}
            ControlButton { text:"Refresh";enabled:!page.busy && !page.info.token; onClicked:page.send({op:"read"}) }
        }
        Item {
            Layout.fillWidth:true;Layout.fillHeight:true
            Glass {anchors.fill:parent;large:true;accent:"#9fb7ff"}
            Row {
                anchors.centerIn:parent; spacing:page.slim?18:40
                Repeater {
                    model:["Caps", "A", page.shown ? page.looks.find(x=>x.id===page.shown).result : "?"]
                    Item {
                        required property int index
                        required property string modelData
                        width:page.slim ? 123 : 161;height:Math.min(141,Math.max(82,parent.parent.height-52))
                        Glass {anchors.fill:parent;accent:index===2 && page.shown?"#67eddc":"#88aaff"; checked:index===2 && !!page.shown;lit:!!page.shown}
                        Text { anchors.centerIn:parent;text:modelData;color:index===2 && page.shown?"#76fee6":"#edf3ff"
                            font.family:"Inter";font.bold:true;font.pixelSize:page.slim?26:33 }
                    }
                }
            }
        }
        Text {
            text:page.available && (page.peek || page.info.token) ? "Previewing " + page.label(page.shown) + "   ·   In use  " + page.label(page.info.active) :
                 page.busy ? "Reading your keyboard…" : page.info.active ? "In use  " + page.label(page.info.active) + "   ·   All keyboards" : "Current choice unavailable"
            color:"#cbdef3";font.family:"Inter";font.pixelSize:15
        }
        RowLayout {
            Layout.fillWidth:true;spacing:10
            Repeater {
                model:page.looks
                AbstractButton {
                    id: pick
                    required property var modelData
                    objectName: "caps-" + modelData.id
                    Layout.fillWidth:true;Layout.preferredWidth:1;Layout.preferredHeight:112
                    enabled:page.available && !page.busy
                    hoverEnabled:enabled; focusPolicy:Qt.StrongFocus
                    Accessible.name:modelData.name + ". " + modelData.hint
                    onHoveredChanged:page.peek = hovered ? modelData.id : ""
                    onVisualFocusChanged:page.peek = visualFocus ? modelData.id : ""
                    onClicked: page.send({op:"preview",choice:modelData.id})
                    Keys.onReturnPressed: click()
                    background: Glass {accent:page.available?"#64efe3":"#8da5bf";lit:pick.hovered || pick.visualFocus;checked:page.info.choice===pick.modelData.id;focused:pick.visualFocus}
                    contentItem: Column {
                        topPadding:16;spacing:7
                        Text {
                            width:parent.width;text:(page.info.active === pick.modelData.id?"✓  ":"")+pick.modelData.name
                            color:page.available?"#7aeedd":"#c3d1e1";font.family:"Inter";font.pixelSize:17;font.bold:true;horizontalAlignment:Text.AlignHCenter
                        }
                        Text {
                            width:parent.width-26;x:13;text:pick.modelData.hint;color:"#c2d5e8";font.family:"Inter";font.pixelSize:page.slim?12:14
                            wrapMode:Text.WordWrap;horizontalAlignment:Text.AlignHCenter
                        }
                    }
                }
            }
        }
        Text {
            Layout.fillWidth:true;Layout.preferredHeight:40
            text:page.info.note || (page.info.token ? "Keep "+page.label(page.info.choice)+" on all keyboards?" :
                 page.info.status==="applied" ? "Saved. You can undo this change for one minute." :
                 page.info.status==="undone" ? "Your earlier setting is back." : "Choose how this key works on all keyboards.")
            color:page.info.note?"#ffce92":"#bfcfe1";font.family:"Inter";font.pixelSize:14;wrapMode:Text.WordWrap;textFormat:Text.PlainText
        }
        RowLayout {
            spacing:10
            Item {Layout.fillWidth:true}
            ControlButton {text:"Undo"; enabled:!!page.info.undo && !page.busy && !page.info.token;onClicked:page.send({op:"undo",token:page.info.undo})}
            ControlButton {text:"Cancel"; enabled:!!page.info.token && !page.busy;onClicked:page.send({op:"discard"})}
            ControlButton {text:"Keep"; emphasized:true; enabled:!!page.info.token && !page.busy;onClicked:page.send({op:"confirm",token:page.info.token})}
        }
    }
}
