import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Quickshell
import Quickshell.Io

FocusScope {
    id: page
    required property string section
    signal backRequested()
    property var saved: ({})
    property bool busy: false
    property string warning: ""
    property var draft: null
    property int editing: -1
    property bool confirmReset: false
    readonly property bool slim: width < 940
    readonly property bool ready: saved.revision !== undefined && !busy
    readonly property var rules: saved.rules || []
    readonly property color mint: "#60f0d6"
    readonly property color sky: "#91bbff"
    readonly property color peach: "#ffc088"
    readonly property var tabs: ["notifications", "osd", "launcher"]
    readonly property var titles: ["Notifications", "Popups", "Launcher"]

    function send(change = null) {
        if (busy) return
        const exe = Quickshell.env("HYPRBRO_NOCTALIA") || "noctalia"
        if (Quickshell.env("HYPRBRO_NO_LIVE") === "1" && exe === "noctalia") {
            warning = "The desktop shell is unavailable in this session."
            return
        }
        const args = [exe, "msg", "studio-settings"]
        if (change) {
            change.revision = saved.revision
            args.push(JSON.stringify(change))
        }
        busy = true
        const proc = job.createObject(page, {command:args})
        proc.running = true
    }
    function set(key, value) { send({key:key, value:value}) }
    function ruleAction(action,index) { send({key:"rules",action:action,index:index,rule:draft}) }
    function ruleLabel(rule) {
        if (rule.kind === "app") return "App matches “" + rule.text + "”"
        if (rule.kind === "words") return "Message contains “" + rule.text + "”"
        if (rule.matchesApp && rule.matchesWords) return "Custom rule · App and message text"
        if (rule.matchesApp) return "Custom rule · App name"
        return "Custom rule · Message text"
    }
    function edit(index) {
        editing = index
        draft = index < rules.length ? Object.assign({}, rules[index]) :
            {kind:"app",text:"",enabled:true,popup:true,history:true,sound:true,quiet:false}
        input.text = draft.text
        if (draft.kind !== "custom") input.forceActiveFocus()
    }
    function update(key,value) {
        const next = Object.assign({}, draft)
        if (key === "popup" && !value) next.sound = false
        next[key] = value
        draft = next
    }
    Component.onCompleted: send()
    Component {
        id:job
        Process {
            stdout: StdioCollector { id:output }
            onExited: code => {
                let result = null
                if (!code) try { result = JSON.parse(output.text) } catch (ignored) {}
                page.busy = false
                if (result?.revision === undefined) {
                    page.warning = "Couldn’t reach the desktop shell. Choose Reload settings to try again."
                    page.saved = ({})
                } else {
                    page.warning = result.error || ""
                    page.saved = result
                    if (result.recovery === "pending") retry.restart()
                }
                page.draft = null
                page.confirmReset = false
                destroy()
            }
        }
    }
    Timer { id:retry; interval:750; onTriggered:page.send() }

    component Copy: Text {
        Layout.fillWidth:true
        textFormat:Text.PlainText
        font.family:"Inter"; font.pixelSize:14; color:"#c1d1e6"
        wrapMode:Text.Wrap
    }
    component Heading: Copy { font.pixelSize:21; font.weight:Font.DemiBold; color:"#f4f8ff" }
    component Box: Pane {
        property color tint: page.mint
        padding:page.slim?16:22
        Layout.fillWidth:true
        Layout.alignment:Qt.AlignTop
        background:Glass {large:true;accent:parent.tint}
    }
    component Field: TextField {
        color:"#f1f6ff";font.family:"Inter";font.pixelSize:15
        implicitHeight:43;leftPadding:14;rightPadding:12
        placeholderTextColor:"#a5bed6";selectByMouse:true
        background:Glass {focused:parent.activeFocus}
    }
    component Choice: AbstractButton {
        id:sw
        property string detail:""
        property color tint:page.mint
        Layout.fillWidth:true;implicitHeight:Math.max(42,labels.implicitHeight+8)
        hoverEnabled:true
        contentItem:RowLayout {
            spacing:12
            ColumnLayout {
                id:labels;spacing:3;Layout.fillWidth:true
                Copy {text:sw.text;color:"#eff7ff";font.pixelSize:15;font.weight:Font.Medium}
                Copy {text:sw.detail;visible:!!text;font.pixelSize:13}
            }
            Rectangle {
                implicitWidth:46;implicitHeight:25;radius:13
                color:sw.checked?sw.tint:"#293c54"
                border.color:sw.visualFocus||sw.hovered?"white":sw.checked?sw.tint:"#5d7493"
                Rectangle {
                    x:sw.checked?24:4;y:4;width:17;height:17;radius:9
                    color:sw.checked?"#0d2431":"#c4d6ee"
                }
            }
        }
        opacity:enabled?1:0.55
        Accessible.role:Accessible.CheckBox
        Accessible.checked:checked
        Keys.onReturnPressed:click()
    }
    component Setting: Choice {
        required property string field
        checked:!!page.saved[field]
        onClicked:page.set(field,!checked)
    }
    component Line: Rectangle {Layout.fillWidth:true;implicitHeight:1;color:"#364861"}
    component Placement: ColumnLayout {
        id:loc
        required property string field
        property color tint:page.mint
        readonly property var positions:["top_left","top_center","top_right","bottom_left","bottom_center","bottom_right"]
        Layout.fillWidth:true;spacing:8
        Rectangle {
            Layout.fillWidth:true;implicitHeight:148;radius:10;color:"#081525";border.color:"#47627c"
            GridLayout {
                anchors.fill:parent;anchors.margins:10;columns:3;rowSpacing:26
                Repeater {
                    model:loc.positions
                    ControlButton {
                        required property string modelData
                        required property int index
                        Layout.fillWidth:true;Layout.preferredWidth:1
                        checked:page.saved[loc.field]===modelData;accent:loc.tint;emphasized:checked
                        text:["Top left","Top center","Top right","Bottom left","Bottom center","Bottom right"][index]
                        onClicked:page.set(loc.field,modelData)
                    }
                }
            }
        }
    }

    ColumnLayout {
        anchors.fill:parent;anchors.margins:page.slim?16:28;spacing:15
        RowLayout {
            Layout.fillWidth:true;spacing:10
            ControlButton {text:"‹  Toggles";onClicked:page.backRequested()}
            Item {Layout.fillWidth:true}
            ControlButton {text:"Undo";enabled:page.ready && !!page.saved.undo && !page.draft;onClicked:page.send({key:"undo"})}
            ControlButton {text:"Reload settings";enabled:!page.busy;onClicked:page.send()}
        }
        RowLayout {
            spacing:12
            Repeater {
                model:page.tabs
                ControlButton {
                    required property int index
                    required property string modelData
                    Layout.fillWidth:true;Layout.preferredWidth:1;implicitHeight:50;textSize:16
                    text:page.titles[index];checked:page.section===modelData;emphasized:checked
                    accent:[page.mint,page.sky,page.peach][index]
                    onClicked:{page.section=modelData;page.draft=null;page.confirmReset=false;scroll.contentY=0}
                }
            }
        }
        Copy {visible:!!text;text:page.warning;color:page.peach}
        Flickable {
            id:scroll
            Layout.fillWidth:true;Layout.fillHeight:true;clip:true
            contentWidth:width;contentHeight:body.implicitHeight+10
            boundsBehavior:Flickable.StopAtBounds
            ScrollBar.vertical:ScrollBar {}
            ColumnLayout {
                id:body;width:scroll.width-12;spacing:14
                visible:page.saved.revision!==undefined;enabled:!page.busy
                Box {
                    visible:!!page.saved.trouble || !!page.saved.unavailable || !!page.saved.recovery
                    tint:page.peach
                    contentItem:ColumnLayout {
                        Copy {
                            visible:!page.confirmReset
                            color:page.peach
                            text:page.saved.recovery==="pending"?"Resetting encrypted storage…":
                                page.saved.recovery || (page.saved.trouble?
                                "Saved data could not be unlocked. Restore your "+(page.saved.fileKey?"key file":"original encryption key")+" and try again.":
                                "History is only available for this session. Check your encryption key and try again.")
                        }
                        Heading {visible:page.confirmReset;text:"Delete saved data?"}
                        Copy {
                            visible:page.confirmReset
                            text:"This permanently deletes notification history and its images, saved clipboard history and cached calendar events. "+
                                 (page.saved.fileKey?"Your key file stays unchanged. ":"The shared key in your keyring will be replaced. ")+
                                 "Undo can’t bring this data back."
                        }
                        RowLayout {
                            visible:page.saved.recovery!=="pending" && (!!page.saved.unavailable || !!page.saved.trouble)
                            ControlButton {text:page.confirmReset?"Cancel":"Try again";onClicked:{
                                if (page.confirmReset) page.confirmReset=false
                                else {page.send({key:"retry"});retry.restart()}
                            }}
                            ControlButton {
                                visible:!!page.saved.trouble && !page.confirmReset
                                text:"Delete saved data…";accent:"#ffada9";emphasized:true
                                onClicked:page.confirmReset=true
                            }
                            ControlButton {
                                id:erase
                                visible:page.confirmReset
                                text:"Delete saved data"
                                background:Glass {
                                    solid:erase.down?"#92213a":erase.hovered?"#d42c45":"#bd203c"
                                    accent:"#ff8793";lit:true;focused:erase.visualFocus
                                }
                                onClicked:page.send({key:"reset",confirm:"delete-encrypted-stores"})
                            }
                        }
                    }
                }
                GridLayout {
                    Layout.fillWidth:true;columns:page.slim?1:2;columnSpacing:16;rowSpacing:14
                    visible:page.section==="notifications"
                    Box {
                        Layout.preferredWidth:440
                        contentItem:ColumnLayout {
                            spacing:14
                            RowLayout {
                                SignalArt {implicitWidth:50;implicitHeight:50;name:"notifications"}
                                Heading {text:"Saved history"}
                            }
                            Setting {text:"Group by app";field:"group";detail:"Keep the most recent app at the top."}
                            Line {}
                            Setting {text:"Keep dismissed messages";field:"keep";detail:"Save messages even after you dismiss their popups."}
                            Line {}
                            Copy {text:"Keep messages for";color:"#f1f7ff";font.weight:Font.Medium}
                            GridLayout {
                                columns:2;columnSpacing:8;rowSpacing:8;Layout.fillWidth:true
                                Repeater {
                                    model:[24,168,720,0]
                                    ControlButton {
                                        required property int index
                                        required property int modelData
                                        Layout.fillWidth:true;Layout.preferredWidth:1
                                        text:["1 day","1 week","1 month","No limit"][index]
                                        checked:page.saved.hours===modelData;emphasized:checked
                                        onClicked:if (!checked) page.set("hours",modelData)
                                    }
                                }
                                ControlButton {
                                    Layout.columnSpan:2;Layout.fillWidth:true
                                    visible:page.saved.hours!==undefined && ![24,168,720,0].includes(page.saved.hours)
                                    checked:true;emphasized:true;text:"Custom · "+page.saved.hours+" hours"
                                }
                            }
                            Copy {font.pixelSize:13;text:"History holds up to 100 messages. A shorter limit clears older messages. Undo restores only the limit."}
                        }
                    }
                    Box {
                        tint:page.sky;Layout.preferredWidth:625
                        contentItem:ColumnLayout {
                            spacing:12
                            RowLayout {
                                Heading {text:page.draft?(page.editing===page.rules.length?"New rule":"Edit rule"):"Notification rules"}
                                ControlButton {visible:!page.draft;text:"+  Add rule";accent:page.sky;emphasized:true;onClicked:page.edit(page.rules.length)}
                            }
                            ColumnLayout {
                                visible:!page.draft;Layout.fillWidth:true;spacing:12
                                Copy {text:"The first matching rule decides what happens. Move exceptions above broader rules."}
                                Line {}
                                Copy {visible:!page.rules.length;text:"No rules yet. Try silencing a busy chat while keeping its messages in history.";Layout.topMargin:14;Layout.bottomMargin:24}
                                Repeater {
                                    model:page.rules
                                    RowLayout {
                                        required property int index
                                        required property var modelData
                                        Layout.fillWidth:true;spacing:6
                                        Copy {Layout.fillWidth:false;Layout.preferredWidth:29;Layout.minimumWidth:29;color:page.sky;text:String(index+1).padStart(2,"0");font.bold:true}
                                        ColumnLayout {
                                            Layout.fillWidth:true;spacing:3
                                            Copy {
                                                font.weight:Font.DemiBold;color:"#f2f6ff";font.pixelSize:16
                                                text:page.ruleLabel(modelData)
                                            }
                                            Copy {visible:modelData.kind==="custom";font.pixelSize:12;text:"Uses a pattern from your old settings"}
                                            Copy {font.pixelSize:12;text:!modelData.enabled?"Paused":
                                                [modelData.popup?"Popup":"",modelData.history?"History":"",modelData.sound?"Sound":"",modelData.quiet?"Through quiet time":""].filter(x=>x).join("  ·  ") || "Silent, no history"}
                                        }
                                        ControlButton {text:"↑";textSize:18;Accessible.name:"Move rule up";enabled:index>0;onClicked:page.ruleAction("up",index)}
                                        ControlButton {text:"↓";textSize:18;Accessible.name:"Move rule down";enabled:index<page.rules.length-1;onClicked:page.ruleAction("down",index)}
                                        ControlButton {text:"Edit";onClicked:page.edit(index)}
                                    }
                                }
                            }
                            ColumnLayout {
                                visible:!!page.draft;Layout.fillWidth:true;spacing:7
                                RowLayout {
                                    visible:page.draft?.kind!=="custom"
                                    ControlButton {text:"App name";checked:page.draft?.kind==="app";onClicked:page.update("kind","app")}
                                    ControlButton {text:"Message";checked:page.draft?.kind==="words";onClicked:page.update("kind","words")}
                                    Field {id:input;Layout.fillWidth:true;Layout.minimumWidth:90;maximumLength:512;placeholderText:page.draft?.kind==="words"?"Words in title or body":"e.g. Messages";Accessible.name:placeholderText}
                                }
                                Copy {visible:page.draft?.kind==="custom";text:"Custom rule · The existing match and advanced options will stay intact."}
                                Repeater {
                                    model:["enabled","popup","history","sound","quiet"]
                                    Choice {
                                        required property int index
                                        required property string modelData
                                        tint:page.sky;checked:!!page.draft?.[modelData]
                                        text:["Rule enabled","Show a popup","Keep in history","Play a sound","Allow through quiet time"][index]
                                        onClicked:page.update(modelData,!checked)
                                    }
                                }
                                RowLayout {
                                    ControlButton {text:"Remove";accent:"#ff958b";visible:!!page.draft?.removable;onClicked:page.ruleAction("remove",page.editing)}
                                    Item {Layout.fillWidth:true}
                                    ControlButton {text:"Cancel";onClicked:page.draft=null}
                                    ControlButton {
                                        text:"Save rule";emphasized:true;enabled:page.draft?.kind==="custom" || !!input.text.trim()
                                        onClicked:{page.update("text",input.text);page.ruleAction(page.editing===page.rules.length?"add":"edit",page.editing)}
                                    }
                                }
                            }
                        }
                    }
                }
                GridLayout {
                    Layout.fillWidth:true;columns:page.slim?1:2;columnSpacing:16;rowSpacing:14
                    visible:page.section==="osd"
                    Box {
                        Layout.preferredWidth:1
                        contentItem:ColumnLayout {
                            spacing:15
                            Heading {text:"Notification popups"}
                            Copy {text:"Choose a spot on the screen for app messages."}
                            Placement {field:"position"}
                            Copy {text:"Show on";font.bold:true;color:"#f2f6ff"}
                            Flow {
                                Layout.fillWidth:true;Layout.preferredHeight:childrenRect.height;spacing:6
                                Repeater {
                                    model:["all","focused"].concat(page.saved.outputs||[])
                                    ControlButton {
                                        required property string modelData
                                        required property int index
                                        text:index===0?"Every screen":index===1?"Active screen":page.saved.screenLabels?.[modelData] || "Screen"
                                        checked:page.saved.focused?index===1:!page.saved.screens?.length?index===0:page.saved.screens?.length===1 && page.saved.screens[0]===modelData
                                        onClicked:page.set("screen",modelData)
                                    }
                                }
                            }
                            Copy {visible:!page.saved.focused && !!page.saved.screens?.length;text:"Saved screens · "+(page.saved.screens||[]).map(id=>page.saved.screenLabels?.[id] || "Disconnected screen").join(", ")}
                        }
                    }
                    Box {
                        tint:page.sky;Layout.preferredWidth:1
                        contentItem:ColumnLayout {
                            spacing:10
                            Heading {text:"Volume and brightness"}
                            Setting {field:"indicators";text:"Show desktop indicators";detail:"Choose which changes trigger a popup.";tint:page.sky}
                            Setting {field:"volume";Layout.leftMargin:18;text:"Show when volume changes";enabled:!!page.saved.indicators;tint:page.sky}
                            Setting {field:"brightness";Layout.leftMargin:18;text:"Show when brightness changes";enabled:!!page.saved.indicators;tint:page.sky}
                            Placement {
                                field:"indicatorPosition";tint:page.sky
                                enabled:!!page.saved.indicators && !!(page.saved.volume || page.saved.brightness || page.saved.otherIndicators)
                                opacity:enabled?1:0.5
                            }
                        }
                    }
                }
                Box {
                    visible:page.section==="launcher";tint:page.peach
                    contentItem:GridLayout {
                        columns:page.slim?1:2;columnSpacing:36;rowSpacing:14
                        Rectangle {
                            Layout.fillWidth:true;Layout.preferredWidth:420;implicitHeight:260;radius:14;color:"#0c192b"
                            Grid {
                                anchors.centerIn:parent;columns:page.saved.grid?3:1;spacing:14
                                Repeater {
                                    model:[
                                        {title:"Firefox",icon:"firefox"},
                                        {title:"Dolphin",icon:"org.kde.dolphin"},
                                        {title:"kitty",icon:"kitty"},
                                        {title:"Calculator",icon:"org.gnome.Calculator"},
                                        {title:"mpv",icon:"mpv"}
                                    ]
                                    Row {
                                        required property var modelData
                                        spacing:12
                                        Image {
                                            width:32;height:32;sourceSize:Qt.size(64,64)
                                            source:Quickshell.iconPath(parent.modelData.icon)
                                        }
                                        Copy {visible:!page.saved.grid;anchors.verticalCenter:parent.verticalCenter;width:82;text:parent.modelData.title}
                                    }
                                }
                            }
                        }
                        ColumnLayout {
                            Layout.preferredWidth:490;Layout.fillWidth:true;spacing:13
                            Heading {text:"App launcher"}
                            Setting {field:"grid";text:"Show apps in a grid";detail:"Turn off for a list.";tint:page.peach}
                            Line {}
                            Setting {field:"track";text:"Remember apps I open";detail:"Keep a local count of launches.";tint:page.peach}
                            Setting {field:"sort";text:"Show frequent apps first";enabled:!!page.saved.track;tint:page.peach}
                        }
                    }
                }
            }
        }
    }
}
