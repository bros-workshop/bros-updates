import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick.Window
import Quickshell
import Quickshell.Io
import "../adaptive" as A

// The system's own clock, read and set through its owner, bro clock. A change brings up the password window by itself.
FocusScope {
    id: page
    signal backRequested()
    signal studioRequested(string area, string option)
    property string key: ""
    property var saved: ({})
    property var places: []
    property string notice: ""
    property string warning: ""
    property bool busy: false
    property bool reducedMotion: true
    property double tick: Date.now()
    readonly property bool slim: width < 900
    readonly property bool ready: saved.zone !== undefined && !busy
    readonly property var place: places.find(p => p.value === saved.zone) || null
    readonly property date now: wall(place)
    readonly property var months: ["January","February","March","April","May","June","July","August","September","October","November","December"]
    readonly property var days: ["Sunday","Monday","Tuesday","Wednesday","Thursday","Friday","Saturday"]
    // A Date whose UTC fields read as the wall clock in that place.
    function wall(p) { return new Date(tick + (p ? p.minutes : -new Date(tick).getTimezoneOffset())*60000) }
    function hours(d) {
        const h = d.getUTCHours(), m = String(d.getUTCMinutes()).padStart(2,"0")
        return saved.twelve === false ? String(h).padStart(2,"0")+":"+m : (h%12 || 12)+":"+m+(h < 12 ? " AM" : " PM")
    }
    function day(d) { return months[d.getUTCMonth()]+" "+d.getUTCDate()+", "+d.getUTCFullYear() }
    function run(args, done) {
        busy = true
        const job = worker.createObject(page, {command:["python3","-IB",Quickshell.env("HYPRBRO_ROOT")+"/studio/system_controls.py","clock"].concat(args), done})
        job.running = true
    }
    function read(after = "") {
        run(["read"], (reply,error) => {
            busy = false; warning = after || error
            if (!reply) return
            saved = reply.current; places = reply.places
        })
    }
    function change(what, value) {
        if (!ready) return
        notice = ""; warning = ""
        run(["set",what,value], (reply,error) => {
            busy = false
            // The system may have taken part of it, so what shows is read again.
            if (!reply) { read(error); return }
            saved = reply.current; notice = reply.said; tick = Date.now()
            if (what === "time") { date.typed = false; time.typed = false }
            if (what === "zone") city.clear()
            if (what === "bar") onBar.settled()
        })
    }
    function setByHand() {
        const words = [date.typed ? date.text : "", time.typed ? time.text : ""].join(" ").trim()
        if (words) change("time", words)
    }
    Component.onCompleted: read()
    Window.onActiveChanged: if (Window.active && ready) read()
    onReadyChanged: if (ready && key) {
        const at = ({"clock.zone":city,"clock.time":time,"clock.internet":internet,"clock.bar":onBar.field})[key]
        key = ""
        if (at) at.forceActiveFocus(Qt.TabFocusReason)
    }
    Timer {
        running: page.visible; repeat: true; triggeredOnStart: true; interval: 1000
        onTriggered: { page.tick = Date.now(); interval = 1004 - page.tick%1000 }
    }
    Component {
        id: worker
        Process {
            required property var done
            stdout: StdioCollector {id:out}
            stderr: StdioCollector {id:err}
            onExited: code => {
                let result = null
                if (code === 0) try { result = JSON.parse(out.text) } catch (e) {}
                done(result, result ? "" : err.text.trim().split("\n").pop().slice(-190) || "The system’s clock service isn’t answering.")
                destroy()
            }
        }
    }
    component Words: Text {
        color:"#c5d6e9"; font.family:"Inter"; font.pixelSize:page.slim?13:14; textFormat:Text.PlainText
        wrapMode:Text.WordWrap; Layout.fillWidth:true
        Accessible.role:Accessible.StaticText; Accessible.name:text
    }
    component Title: Words { color:"#eaf5ff"; font.pixelSize:16; font.bold:true; Accessible.role:Accessible.Heading }
    component Field: TextField {
        color:"#f1f6ff"; font.family:"Inter"; font.pixelSize:15; placeholderTextColor:"#aec3d8"; selectByMouse:true
        Layout.preferredHeight:40; leftPadding:12; rightPadding:12; enabled:page.saved.zone !== undefined
        background: Glass {focused:parent.activeFocus}
    }
    // The clock's own reading, until someone types.
    component Reading: Field {
        id: reading
        property string shown
        property bool typed: false
        readOnly: page.busy
        Binding {target:reading; property:"text"; value:reading.shown; when:!reading.typed}
        onTextEdited: typed = true
        onActiveFocusChanged: if (activeFocus) selectAll()
        onAccepted: page.setByHand()
        Keys.onShortcutOverride: event => event.accepted = event.key === Qt.Key_Escape && typed
        Keys.onEscapePressed: { typed = false; selectAll() }
    }
    ColumnLayout {
        anchors.fill:parent; anchors.margins:page.slim?18:28; spacing:page.slim?10:16
        RowLayout {
            Layout.fillWidth:true; spacing:18
            ControlButton {text:"‹  Back"; onClicked:page.backRequested()}
            Column {
                spacing:1
                Text {text:"Clock"; color:"#eef6ff"; font.family:"Inter"; font.pixelSize:25; font.bold:true; Accessible.role:Accessible.Heading; Accessible.name:text}
                Text {text:"Date and time"; color:"#a4bed9"; font.family:"Inter"; font.pixelSize:13; Accessible.role:Accessible.StaticText; Accessible.name:text}
            }
        }
        GridLayout {
            columns:page.slim?1:2; columnSpacing:28; rowSpacing:10
            Layout.fillWidth:true; Layout.fillHeight:true
            ColumnLayout {
            Layout.fillWidth:true; Layout.fillHeight:!page.slim; Layout.preferredWidth:480; spacing:page.slim?10:16
            Item {
                id: pane
                readonly property bool tight: width < 620
                Layout.fillWidth:true; Layout.preferredHeight:page.slim?132:tight?172:250
                A.Prism {anchors.fill:parent; edge:"#ffcd78"; side:"#ff8f7a"; body:"#081322"; beam:true; rays:.45; calm:page.reducedMotion}
                SignalArt {
                    id: dial
                    name:"clock"; accent:"#ffcd78"; level:page.now.getUTCHours()*60+page.now.getUTCMinutes()
                    x:pane.tight?18:30; width:page.slim?104:pane.tight?120:190; height:width; anchors.verticalCenter:parent.verticalCenter
                }
                Column {
                    id: face
                    visible:page.saved.zone !== undefined
                    x:dial.x+dial.width+(pane.tight?14:28); width:parent.width-x-(pane.tight?18:28); spacing:pane.tight?2:5; anchors.verticalCenter:parent.verticalCenter
                    Text {
                        width:parent.width; text:page.hours(page.now); fontSizeMode:Text.HorizontalFit
                        color:"#ffffff"; font.family:"Inter"; font.weight:Font.DemiBold; font.pixelSize:page.slim?40:pane.tight?50:76; font.features:({tnum:1}); Accessible.role:Accessible.StaticText; Accessible.name:text
                    }
                    Words {
                        width:parent.width; font.pixelSize:pane.tight?14:18; color:"#eaf5ff"
                        text:page.days[page.now.getUTCDay()]+", "+page.day(page.now)+(page.place ? "  ·  "+page.place.label : "")
                    }
                    Words {
                        width:parent.width; font.pixelSize:pane.tight?13:15; color:"#ffcd78"
                        text:page.saved.internet ? "Set from the internet" : "This PC’s own clock"
                    }
                }
            }
            BarClock {id:onBar; page:page; Layout.fillWidth:true; Layout.topMargin:page.slim?0:8}
            Item {visible:!page.slim; Layout.fillHeight:true}
            }
            ColumnLayout {
                Layout.fillWidth:true; Layout.fillHeight:true; Layout.preferredWidth:560; spacing:page.slim?8:12
                RowLayout {
                    spacing:16
                    ColumnLayout {
                        spacing:3
                        Title {text:"Set it from the internet"}
                        Words {text:"Asks "+(page.saved.server || "time.cloudflare.com")+" while this PC is online. The server sees this PC’s internet address."}
                    }
                    ControlButton {
                        id: internet
                        Layout.preferredWidth:104; enabled:page.ready; checked:page.saved.internet === true
                        text:page.saved.internet ? "Turn off" : "Turn on"; Accessible.name:text+" setting the clock from the internet"
                        onClicked:page.change("internet",page.saved.internet ? "off" : "on")
                    }
                }
                Rectangle {Layout.fillWidth:true; implicitHeight:1; color:"#39485d"}
                RowLayout {
                    Title {text:"Set this PC’s time by hand"; Layout.fillWidth:false}
                    Words {text:"Asks for your password"; color:"#a4bed9"; wrapMode:Text.NoWrap; elide:Text.ElideRight}
                    Words {
                        visible:page.saved.internet === true && (date.typed || time.typed); horizontalAlignment:Text.AlignRight
                        text:"Turns off the internet"; color:"#ffcf94"; wrapMode:Text.NoWrap
                    }
                }
                RowLayout {
                    spacing:9
                    Reading {id:date; Layout.fillWidth:true; shown:page.day(page.now); maximumLength:40; Accessible.name:"Date"}
                    Reading {id:time; Layout.preferredWidth:112; shown:page.hours(page.now); maximumLength:16; Accessible.name:"Time"}
                    ControlButton {
                        text:"Set the clock"; emphasized:enabled; enabled:page.ready && (date.typed || time.typed)
                        onClicked:page.setByHand()
                    }
                }
                Rectangle {Layout.fillWidth:true; implicitHeight:1; color:"#39485d"}
                RowLayout {
                    spacing:16
                    Title {text:"Time zone"; Layout.fillWidth:false}
                    Field {
                        id: city
                        Layout.fillWidth:true; placeholderText:"Search for a city or a country"; Accessible.name:placeholderText
                        onTextChanged: { list.currentIndex = text ? 0 : -1; list.positionViewAtBeginning() }
                        Keys.onDownPressed: list.currentIndex = Math.min(list.count-1,list.currentIndex+1)
                        Keys.onUpPressed: list.currentIndex = Math.max(0,list.currentIndex-1)
                        onAccepted: if (list.currentIndex >= 0 && list.found[list.currentIndex]) page.change("zone",list.found[list.currentIndex].value)
                        Keys.onShortcutOverride: event => event.accepted = event.key === Qt.Key_Escape && !!text
                        Keys.onEscapePressed: clear()
                    }
                }
                ListView {
                    id: list
                    // This PC's own city leads until someone searches. A city that starts with the words comes before the rest.
                    readonly property var found: {
                        const plain = t => t.toLowerCase().normalize("NFD").replace(/[̀-ͯ]/g,"")
                        const words = plain(city.text).split(/\s+/).filter(Boolean)
                        if (!words.length) return page.place ? [page.place].concat(page.places.filter(p => p !== page.place)) : page.places
                        const rank = p => plain(p.label).startsWith(words[0]) ? 0 : 1
                        return page.places.filter(p => words.every(w => plain(p.label+" "+p.help+" "+p.value).includes(w))).sort((a,b) => rank(a)-rank(b))
                    }
                    Layout.fillWidth:true; Layout.fillHeight:true; Layout.minimumHeight:80
                    model:found.length; currentIndex:-1; clip:true; boundsBehavior:Flickable.StopAtBounds; reuseItems:true
                    ScrollBar.vertical: ScrollBar {policy:list.contentHeight > list.height ? ScrollBar.AlwaysOn : ScrollBar.AlwaysOff; contentItem: Rectangle {implicitWidth:4; radius:3; color:"#4c6f8c"}}
                    delegate: AbstractButton {
                        id: row
                        required property int index
                        readonly property var at: list.found[index] || ({label:"",help:"",minutes:0})
                        readonly property bool mine: at === page.place
                        // Typing stays in the search field while the arrows move this, so say it.
                        readonly property bool aimed: ListView.isCurrentItem
                        onAimedChanged: if (aimed && city.activeFocus) Accessible.announce(at.label+", "+at.help+", "+page.hours(page.wall(at)))
                        width:list.width-12; height:38; hoverEnabled:true; enabled:page.ready; focusPolicy:Qt.NoFocus
                        HoverHandler {cursorShape:Qt.PointingHandCursor}
                        Accessible.name:at.label+", "+at.help+(mine ? ", in use" : "")
                        onClicked:page.change("zone",at.value)
                        background: Rectangle {
                            radius:6; anchors.fill:parent; anchors.margins:1
                            color:row.mine ? "#28ffcd78" : row.hovered || list.currentIndex === row.index ? "#1d3049" : "transparent"
                        }
                        contentItem: RowLayout {
                            spacing:10
                            Words {Accessible.ignored:true; Layout.fillWidth:false; Layout.leftMargin:8; text:(row.mine?"✓  ":"")+row.at.label; font.bold:true; color:row.mine?"#ffcd78":"#eaf5ff"; wrapMode:Text.NoWrap}
                            Words {Accessible.ignored:true; text:row.at.help; font.pixelSize:13; color:"#a4bed9"; wrapMode:Text.NoWrap; elide:Text.ElideRight}
                            Words {Accessible.ignored:true; Layout.fillWidth:false; Layout.rightMargin:8; text:page.hours(page.wall(row.at)); wrapMode:Text.NoWrap; font.features:({tnum:1})}
                        }
                    }
                    Words {visible:!list.count && !!city.text; x:10; y:10; width:list.width-20; text:"No city by that name. Try a bigger one nearby."; onVisibleChanged:if (visible) Accessible.announce(text)}
                }
            }
        }
        Words {
            Layout.preferredHeight:20; wrapMode:Text.NoWrap; elide:Text.ElideRight
            text:page.warning || (page.busy ? (page.saved.zone === undefined ? "Reading the clock…" : "Setting the clock…") : page.notice)
            color:page.warning ? "#ffca8e" : "#d1e9f7"
            onTextChanged:if (text) Accessible.announce(text)
        }
    }
}
