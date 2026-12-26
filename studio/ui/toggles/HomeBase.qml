import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick.Window
import Quickshell
import Quickshell.Io
import "../adaptive" as A

// The saved Wi-Fi networks where a swipe unlocks the screen. Bouncer lists them, checks them and saves the choice.
FocusScope {
    id: page
    signal backRequested()
    signal navigateRequested(string page, string key)
    property var saved: ({})
    property string notice: ""
    property string warning: ""
    property bool busy: false
    // The network whose weaker rule is being explained before it is turned on.
    property string asking: ""
    property bool reducedMotion: true
    // The Deck's wallpaper, which the lock screen opens onto.
    property string wallpaper: ""
    // The network whose two rules are in view. Until one is picked, the one this PC is on.
    property string opened: ""
    readonly property string inHand: opened || (networks.find(n => n.connected && !n.why) || networks.find(n => n.rule !== "off" && !n.why) || networks.find(n => !n.why))?.uuid || ""
    // Pointing at a rule shows the lock screen it brings.
    property var pointed: null
    readonly property bool beside: width >= 1150
    readonly property bool slim: width < 900
    readonly property bool failed: saved.networks === undefined && !!warning
    readonly property bool ready: saved.networks !== undefined && !busy
    readonly property var networks: saved.networks || []
    readonly property int chosen: saved.chosen || 0
    readonly property color gold: "#ffcd78"
    readonly property string risk: "Nearby networks can be imitated, and then anyone with your PC could swipe in."
    readonly property string here: networks.find(n => n.uuid === saved.at)?.name || ""
    function names(rule) { return networks.filter(n => n.rule === rule).map(n => n.name).join(", ") }
    readonly property bool swiping: !!pointed || saved.swipe === true || !!saved.now && saved.now !== "off"
    readonly property var now: failed ? ({head:"Home Base isn’t ready on this computer", text:warning})
        : saved.networks === undefined ? ({head:"", text:"Reading your saved networks…"})
        : pointed ? ({head:pointed.name, text:pointed.way === "range" ? "Swipe to unlock while this network is nearby." : "Swipe to unlock while you’re on this network."})
        : !chosen ? ({head:"No Home Base yet", text:"The lock screen asks for your password everywhere."})
        : saved.swipe ? ({head:"Swipe works everywhere", text:"The lock screen doesn’t ask for your password now, so Home Base has nothing to add. Your networks are kept for when it does."})
        : saved.now === "connected" ? ({head:"You’re home", text:"Swipe to unlock while you’re on "+here+".", on:true})
        : saved.now === "range" ? ({head:"Home is in range", text:"Swipe to unlock while "+here+" is nearby.", on:true})
        : names("range") ? ({head:"Not on a Home Base", text:"When you swipe, the lock screen looks for "+names("range")+". If it isn’t there, it asks for your password."})
        : ({head:"Away from home", text:"The lock screen asks for your password here."})
    function run(args, done) {
        busy = true
        const job = worker.createObject(page, {command:["python3","-IB",Quickshell.env("HYPRBRO_ROOT")+"/studio/system_controls.py","home-base"].concat(args), done})
        job.running = true
    }
    function read(after = "") {
        run(["read"], (reply,error) => { busy = false; warning = after || error; if (reply) saved = reply.current })
    }
    function change(args) {
        if (!ready) return
        notice = ""; warning = ""; asking = ""; pointed = null
        run(args, (reply,error) => {
            busy = false
            if (!reply) { read(error); return }
            saved = reply.current; notice = reply.said
        })
    }
    function pick(network, rule) {
        if (network.rule === rule) asking = ""
        else if (rule === "range" && asking !== network.uuid) asking = network.uuid
        else change(["set",rule,network.uuid])
    }
    Component.onCompleted: read()
    Window.onActiveChanged: if (Window.active && ready) read()
    Component {
        id: worker
        Process {
            required property var done
            stdout: StdioCollector {id:out}
            stderr: StdioCollector {id:err}
            onExited: code => {
                let result = null
                if (code === 0) try { result = JSON.parse(out.text) } catch (e) {}
                done(result, result ? "" : err.text.trim().split("\n").pop().slice(-190) || "The lock screen isn’t answering.")
                destroy()
            }
        }
    }
    component Words: A.Label {
        height:implicitHeight; fontSizeMode:Text.FixedSize; verticalAlignment:Text.AlignTop; elide:Text.ElideNone
        color:"#c5d6e9"; font.pixelSize:page.slim?13:15; wrapMode:Text.WordWrap
    }
    // One of a network's two rules, with what it means.
    component Rule: AbstractButton {
        id: rule
        required property var network
        required property string way
        property bool best: false
        property string note: ""
        readonly property bool asks: way === "range" && page.asking === network.uuid
        text:way === "range" ? "While in range" : "While connected"
        checked:network.rule === way; enabled:page.ready; hoverEnabled:true; focusPolicy:Qt.StrongFocus; padding:0
        implicitHeight:said.height + 34
        Accessible.role:Accessible.RadioButton; Accessible.name:network.name+", "+text; Accessible.checked:checked; Accessible.description:meaning.text
        readonly property bool aimed: hovered || visualFocus
        onAimedChanged: {
            if (aimed) page.pointed = {rule, way, name:network.name}
            else if (page.pointed?.rule === rule) page.pointed = null
        }
        onClicked: page.pick(network, way)
        Keys.onReturnPressed: click()
        Keys.onEnterPressed: click()
        background: Item {
            A.Prism {
                anchors.fill:parent; edge:page.gold; side:"#ff8f7a"; beam:rule.checked || rule.aimed; rays:rule.checked ? .8 : .25; calm:page.reducedMotion
                body:Qt.tint("#0a1626",Qt.alpha(page.gold,rule.down?.2:rule.checked?.13:rule.aimed?.08:.015))
            }
            Rectangle {anchors.fill:parent; anchors.margins:-4; radius:8; color:"transparent"; border.color:"white"; border.width:rule.visualFocus?2:0}
        }
        contentItem: Item {
            Column {
                id: said
                x:20; y:17; width:parent.width-40; spacing:7
                Row {
                    spacing:10
                    Rectangle {
                        width:18; height:18; radius:9; anchors.verticalCenter:parent.verticalCenter; color:"transparent"
                        border.width:2; border.color:rule.checked ? page.gold : "#6f8aa0"
                        Rectangle {anchors.centerIn:parent; width:8; height:8; radius:4; color:page.gold; visible:rule.checked}
                    }
                    Words {text:rule.text; font.pixelSize:17; font.weight:Font.DemiBold; color:rule.checked ? Qt.tint("#ffffff",Qt.alpha(page.gold,.6)) : "#eef6ff"}
                    Words {visible:rule.best; text:"Recommended"; font.pixelSize:13; color:"#8ff0cf"; anchors.verticalCenter:parent.verticalCenter}
                }
                Words {id:meaning; width:parent.width; text:rule.note; font.pixelSize:14}
                Row {
                    visible:rule.way === "range"; width:parent.width; spacing:3
                    A.Mark {name:"privacy"; tint:"#ffcd8a"; width:32; height:32; x:-4; anchors.verticalCenter:parent.verticalCenter}
                    Words {width:parent.width-35; text:page.risk; font.pixelSize:14; color:"#ffcd8a"}
                }
                Row {
                    visible:rule.asks; spacing:9; topPadding:4
                    ControlButton {text:"Allow in range"; accent:"#ffcf94"; emphasized:true; onClicked:page.pick(rule.network,"range")}
                    ControlButton {text:"Cancel"; onClicked:page.asking = ""}
                }
            }
        }
    }
    // The lock screen's own preview, drawing inside the page (Guest.qml). It locks nothing and lets nobody in.
    QtObject {
        id: around
        readonly property bool calm: page.reducedMotion
        readonly property var ridingDeck: ({wallpaper:page.wallpaper})
        readonly property color panel: "#0a1626"
        readonly property color accent: page.gold
        function localUrl(path) { return path ? "file://" + path : "" }
    }
    // Loaded by name: a machine without the toolkit's compositor module keeps the picture.
    Loader {
        id: nest
        readonly property bool wanted: !page.failed && page.saved.networks !== undefined && !!page.Window.window && GraphicsInfo.api !== GraphicsInfo.Software
        onWantedChanged: if (wanted && !source.toString()) setSource("../GuestHost.qml",{window:page.Window.window})
    }
    // The program sleeps when nobody has touched the page for a minute, and wakes at the next move.
    Timer {
        id: rest
        property bool over: false
        function wake() {over = false; restart()}
        interval:60000; running:!!hosted.item; onTriggered:over = true
    }
    HoverHandler {
        readonly property point at: point.scenePosition
        onAtChanged: rest.wake()
    }
    onPointedChanged: rest.wake()

    Item {
        anchors.fill:parent; anchors.margins:page.slim?18:28
        RowLayout {
            id: top
            width:parent.width; spacing:18
            ControlButton {text:"‹  Back"; onClicked:page.backRequested()}
            Column {
                spacing:1; Layout.fillWidth:true
                Text {text:"Home Base"; color:"#eef6ff"; font.family:"Inter"; font.pixelSize:25; font.bold:true; Accessible.role:Accessible.Heading; Accessible.name:text}
                Text {text:"Swipe at home"; color:"#a4bed9"; font.family:"Inter"; font.pixelSize:13; Accessible.role:Accessible.StaticText; Accessible.name:text}
            }
            ControlButton {
                visible:page.chosen > 0; enabled:page.ready; text:"Turn off Home Base"
                onClicked:page.change(["clear"])
            }
        }
        // What the lock screen does where this PC is now.
        Item {
            id: pane
            y:top.height+18
            width:page.beside ? Math.round(parent.width*.5) : parent.width
            height:page.beside ? screen.height+screen.y+face.height+44 : screen.height+2*screen.y
            A.Prism {anchors.fill:parent; edge:page.gold; side:"#ff8f7a"; body:"#081322"; beam:true; rays:.45; picture:true; calm:page.reducedMotion; answer:page.now.head}
            Item {
                id: screen
                x:page.beside ? 20 : 18; y:x
                width:page.beside ? parent.width-2*x : Math.round(parent.width*.5); height:Math.round(width*9/16)
                Image {
                    anchors.fill:parent; asynchronous:true; mipmap:true; sourceSize.width:1280; visible:!hosted.item?.shown
                    source:"file://"+Quickshell.env("HYPRBRO_ROOT")+"/bouncer/customize/password/"+(page.swiping?"swipe":"ask")+".jpg"
                }
                Loader {
                    id: hosted
                    anchors.fill:parent
                    readonly property bool wanted: page.visible && !!nest.item
                    onWantedChanged: {
                        source = ""
                        if (wanted) setSource("../Guest.qml",{studio:around, host:nest.item, command:[Quickshell.env("HYPRBRO_ROOT")+"/bin/bro","lock","preview","--follow"]})
                    }
                    Binding {target:hosted.item; property:"say"; value:({show:"home-base.connected", value:page.swiping?"here":""})}
                    Binding {target:hosted.item; property:"resting"; value:rest.over}
                }
                Rectangle {anchors.fill:parent; color:"transparent"; border.color:Qt.alpha(page.gold,.3)}
            }
            Column {
                id: face
                x:page.beside ? 28 : screen.x+screen.width+24
                y:page.beside ? screen.y+screen.height+18 : Math.round((parent.height-height)/2)
                width:parent.width-x-28; spacing:7
                Words {width:parent.width; visible:!!text; text:page.now.head; color:"#ffffff"; font.weight:Font.DemiBold; font.pixelSize:page.beside?29:page.slim?20:24}
                Words {width:parent.width; text:page.now.text; color:"#dbe8f4"; font.pixelSize:page.beside?16:page.slim?13:15}
                Item {
                    readonly property bool asks: page.saved.swipe === true && page.chosen > 0
                    visible:asks||page.failed; width:1; height:48
                    ControlButton {y:8; visible:parent.asks; text:"When the lock screen asks  ›"; onClicked:page.navigateRequested("password","password.lock")}
                    ControlButton {y:8; visible:page.failed; enabled:!page.busy; text:"Try again"; onClicked:page.read()}
                }
            }
        }
        Item {
            id: side
            visible:!page.failed
            x:page.beside ? pane.width+28 : 0; y:page.beside ? pane.y : pane.y+pane.height+18
            width:parent.width-x; height:parent.height-y-(foot.text?30:0)
            Column {
                id: lead
                width:parent.width; spacing:4
                Words {text:"Where you swipe to unlock"; color:"#eaf5ff"; font.pixelSize:18; font.weight:Font.DemiBold}
                Words {width:parent.width; text:"Anyone there with your PC can swipe in too. Signing in and administrator prompts still ask for your password."}
            }
            ListView {
                id: list
                y:lead.height+14; width:parent.width; height:parent.height-y
                model:page.networks.length; spacing:10; clip:true; boundsBehavior:Flickable.StopAtBounds
                ScrollBar.vertical: ScrollBar {parent:side; x:side.width+7; y:list.y; height:list.height; policy:list.contentHeight > list.height ? ScrollBar.AlwaysOn : ScrollBar.AlwaysOff; contentItem: Rectangle {implicitWidth:4; radius:3; color:"#4c6f8c"}}
                delegate: Item {
                    id: row
                    required property int index
                    readonly property var at: page.networks[index] || ({uuid:"",name:"",rule:"off"})
                    readonly property bool open: page.inHand === at.uuid && !at.why
                    width:list.width; height:bar.height+(open?rules.height+20:0)
                    A.Prism {
                        anchors.fill:parent; calm:true; rays:.25; beam:row.at.rule !== "off"; opacity:row.at.why ? .5 : 1
                        edge:row.at.rule !== "off" ? page.gold : "#5f7f98"; side:row.at.rule !== "off" ? "#ff8f7a" : "#5f7f98"; body:bar.hovered && !row.open ? "#10233a" : "#0a1626"
                    }
                    AbstractButton {
                        id: bar
                        width:parent.width; height:row.open?74:66; enabled:!row.at.why; hoverEnabled:true; focusPolicy:Qt.StrongFocus
                        Accessible.name:row.at.name+", "+state_.text
                        onClicked:{page.opened = row.at.uuid; page.asking = ""}
                        Rectangle {anchors.fill:parent; radius:8; color:"transparent"; border.color:"white"; border.width:bar.visualFocus?2:0}
                        A.Mark {id:mark; name:"wifi"; tint:row.at.rule !== "off" ? "#ffcd78" : "#8fb4cc"; halo:row.at.rule !== "off"; x:row.open?20:14; width:44; height:44; anchors.verticalCenter:parent.verticalCenter}
                        Column {
                            x:mark.x+mark.width+10; anchors.verticalCenter:parent.verticalCenter; spacing:2
                            width:(state_.visible?state_.x:stop.visible?stop.x:parent.width-10)-x-14
                            Words {width:parent.width; text:row.at.name; font.pixelSize:17; font.weight:Font.DemiBold; color:row.at.why?"#b3c2d3":"#eef6ff"; wrapMode:Text.NoWrap; elide:Text.ElideRight}
                            Words {width:parent.width; visible:!!text; font.pixelSize:13; color:row.at.why?"#a9b9cc":"#8ff0cf"; text:row.at.why||(row.at.connected?"Connected now":""); wrapMode:Text.NoWrap; elide:Text.ElideRight}
                        }
                        Words {
                            id: state_
                            visible:!row.at.why && !(row.open && stop.visible) && !(page.saved.swipe === true && row.at.rule === "off"); anchors.verticalCenter:parent.verticalCenter; x:parent.width-width-22; font.pixelSize:14
                            text:(row.at.rule === "connected" ? "Swipe while connected" : row.at.rule === "range" ? "Swipe while in range" : "Asks for your password")+(row.open?"":"   ›")
                            color:row.at.rule !== "off" ? page.gold : "#a9bfd2"
                        }
                        ControlButton {
                            id: stop
                            visible:row.open && row.at.rule !== "off"; enabled:page.ready; text:"Turn off here"; x:parent.width-width-24; anchors.verticalCenter:parent.verticalCenter
                            onClicked:page.change(["set","off",row.at.uuid])
                        }
                    }
                    Grid {
                        id: rules
                        visible:row.open; x:20; y:bar.height-2; width:parent.width-40
                        columns:width < 560 ? 1 : 2; spacing:12
                        readonly property real one: (width-(columns-1)*spacing)/columns
                        Rule {
                            id: joined
                            network:row.at; way:"connected"; best:true; width:rules.one; height:rules.columns > 1 ? Math.max(implicitHeight,near.implicitHeight) : implicitHeight
                            note:"This PC and the network check each other’s password when they connect, so a copy of its name isn’t enough."
                        }
                        Rule {
                            id: near
                            network:row.at; way:"range"; width:rules.one; height:rules.columns > 1 ? Math.max(implicitHeight,joined.implicitHeight) : implicitHeight
                            note:"Works when the network is only nearby."
                        }
                    }
                }
                Column {
                    visible:page.saved.networks !== undefined && !list.count; x:2; y:8; width:list.width-12; spacing:12
                    Words {width:parent.width; text:page.saved.available ? "No saved Wi-Fi networks yet. Join yours, then come back here." : "Wi-Fi isn’t answering. Try again in a moment."}
                    ControlButton {text:page.saved.available ? "Open Wi-Fi" : "Try again"; onClicked:page.saved.available ? page.navigateRequested("wifi","") : page.read()}
                }
            }
        }
        Words {
            id: foot
            width:parent.width; anchors.bottom:parent.bottom; font.pixelSize:14; wrapMode:Text.NoWrap; elide:Text.ElideRight
            text:page.failed ? "" : page.warning || (page.busy && page.saved.networks !== undefined ? "Saving…" : page.notice)
            color:page.warning ? "#ffca8e" : "#d1e9f7"
            onTextChanged:if (text) Accessible.announce(text)
        }
    }
}
