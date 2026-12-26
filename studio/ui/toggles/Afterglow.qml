import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick.Window
import Quickshell
import Quickshell.Io
import "../adaptive" as A

FocusScope {
    id: page
    signal backRequested()
    signal navigateRequested(string page, string key)
    property var saved: ({})
    property var curve: []
    property string warning: ""
    property bool busy: false
    property bool reducedMotion: true
    property string wallpaper: ""
    property bool sunset: false
    property bool custom: false
    property int lookup: 0
    property var cities: []
    readonly property bool slim: width < 860
    readonly property bool beside: width >= 1150
    readonly property color gold: "#ffb877"
    // While a slider is held, the whole screen shows it. Unknown until the shell has answered.
    readonly property bool holding: warmSlider.pressed || softSlider.pressed
    property var shows: undefined
    // What the night light says: its first sentence, then the rest.
    readonly property var words: {
        const all = (saved.text || saved.label || "").trim(), cut = all.search(/\. [A-Z]/)
        return cut < 0 ? [all.replace(/\.$/,""),""] : [all.slice(0,cut),all.slice(cut+2)]
    }
    readonly property bool worn: holding && shows !== undefined ? shows : saved.worn === true
    readonly property bool available: !!saved.state && curve.length === 101
    readonly property bool ready: available && !busy
    readonly property var helper: ["python3","-IB",Quickshell.env("HYPRBRO_ROOT")+"/studio/system_controls.py","light"]
    function run(args, callback) {
        const job = worker.createObject(page, {command:helper.concat(args),done:callback})
        job.running = true
    }
    function refresh(args, notice = "") {
        if (busy) return
        lookup++
        lookupDelay.stop()
        places.close()
        busy = true
        warning = ""
        run(args,(reply,error) => {
            busy = false
            if (!reply?.current) {
                warning = error || "Afterglow didn’t answer. Try again in a moment."
                // A rejected edit may be a bad time or a lost service. Reread
                // before offering another change, without retrying the edit.
                if (args[0] !== "read") refresh(["read"], warning)
                else {
                    saved = ({})
                    warning = "Couldn’t read the night light settings. Try Refresh, or restart if it stays this way."
                }
                return
            }
            warning = notice
            saved = reply.current
            if (reply.curve) curve = reply.curve
            if (!available) return
            warmSlider.value = saved.warmth
            softSlider.value = saved.softness
            custom = !saved.softness_matched
            sunset = saved.schedule === "sun"
            evening.text = saved.evening || ""
            morning.text = saved.morning || ""
            city.text = saved.place?.name || ""
            cities = []
        })
    }
    Component.onCompleted: refresh(["read"])
    Component {
        id:worker
        Process {
            required property var done
            stdout:StdioCollector {id:out}
            stderr:StdioCollector {id:err}
            onExited:code=>{
                let result = null
                if (code === 0) try { result=JSON.parse(out.text) } catch (e) {}
                done(result,err.text.trim().slice(-190));destroy()
            }
        }
    }
    // Asked again while a slider rests, or the shell takes the look back. It ends when the slider is let go.
    Process {
        id: trial
        property string last: ""
        property bool waits: false
        command:page.helper.concat("try"); running:page.holding && page.ready; stdinEnabled:true
        onRunningChanged:{last = ""; waits = false; page.shows = undefined}
        function ask() {
            if (!running || waits) return
            const look = Math.round(warmSlider.value)+" "+(page.custom ? Math.round(softSlider.value) : "matched")
            if (look === last && !stale.due) return
            last = look; stale.due = false; waits = true
            write(look+"\n")
        }
        stdout:SplitParser {onRead:said => {trial.waits = false; page.shows = said === "true"; if (page.shows) trial.ask()}}
    }
    Timer {interval:60; repeat:true; running:trial.running && page.shows !== false; onTriggered:trial.ask()}
    Timer {id:stale; property bool due: false; interval:500; repeat:true; running:trial.running; onTriggered:due = true}
    component LabelLine: A.Label {
        height:implicitHeight; fontSizeMode:Text.FixedSize; elide:Text.ElideNone; wrapMode:Text.WordWrap
        color:"#c5d6e9"; font.pixelSize:page.slim?13:15
    }
    component Field: TextField {
        color:"#f1f6ff";font.family:"Inter";font.pixelSize:15
        Layout.preferredHeight:39;leftPadding:12;rightPadding:12
        placeholderTextColor:"#aec3d8";selectByMouse:true
        background:Glass {focused:parent.activeFocus}
    }
    component Strength: Slider {
        id: dial
        property string title
        Layout.fillWidth:true;Layout.preferredHeight:34;Layout.minimumWidth:100
        leftPadding:9;rightPadding:9;from:0;to:100;stepSize:1;snapMode:Slider.SnapAlways
        Accessible.name:title
        background:Item {
            x:dial.leftPadding;y:dial.topPadding+dial.availableHeight/2-3
            width:dial.availableWidth;height:6
            Rectangle {anchors.fill:parent;color:"#2b405e";radius:3}
            Rectangle {
                width:dial.visualPosition*parent.width;height:parent.height;radius:3
                gradient:Gradient {
                    orientation:Gradient.Horizontal
                    GradientStop{position:0;color:"#80dcfd"}
                    GradientStop{position:1;color:"#ffae6a"}
                }
            }
        }
        handle:Rectangle {
            x:dial.leftPadding+dial.visualPosition*(dial.availableWidth-width)
            y:dial.topPadding+dial.availableHeight/2-height/2
            implicitWidth:19;implicitHeight:19;radius:10;color:"#fff1da"
            border.width:3;border.color:dial.visualFocus?"#5bfff2":"#ed9e6b"
        }
    }
    Item {
        anchors.fill:parent; anchors.margins:page.slim?18:28
        RowLayout {
            id: top
            width:parent.width; spacing:13
            ControlButton { text:"‹  Back";onClicked:page.backRequested() }
            Column {
                LabelLine {text:"Afterglow";font.pixelSize:25;font.bold:true;color:"#f6f7ff";Accessible.role:Accessible.Heading}
                LabelLine {text:"Night light";font.pixelSize:13;color:"#a4bed9"}
            }
            Item {Layout.fillWidth:true}
            ControlButton {text:"On this Deck  ›";onClicked:page.navigateRequested("longboard","noctalia.nightlight")}
            ControlButton {text:"Refresh";enabled:!page.busy;onClicked:page.refresh(["read"])}
        }
        // The Deck's desktop, as warm as the screen would be.
        Item {
            id: pane
            y:top.height+18
            width:page.beside ? Math.round(parent.width*.5) : parent.width
            height:page.beside ? desk.height+desk.y+face.height+44 : desk.height+2*desk.y
            A.Prism {anchors.fill:parent; edge:page.gold; side:"#ff7f9e"; body:"#081322"; beam:true; rays:.45; picture:true; calm:page.reducedMotion; answer:page.saved.state || ""}
            Item {
                id: desk
                x:page.beside ? 20 : 18; y:x
                width:page.beside ? parent.width-2*x : Math.round(parent.width*.5); height:Math.round(width*9/16)
                NightSample {
                    id:sample
                    anchors.fill:parent; curve:page.curve; wallpaper:page.wallpaper; worn:page.worn || !page.available
                    warmth:Math.round(warmSlider.value);softness:page.custom?Math.round(softSlider.value):-1
                }
                Rectangle {anchors.fill:parent; color:"transparent"; border.color:Qt.alpha(page.gold,.3)}
            }
            Column {
                id: face
                x:page.beside ? 28 : desk.x+desk.width+24
                y:page.beside ? desk.y+desk.height+18 : Math.round((parent.height-height)/2)
                width:parent.width-x-28; spacing:7
                LabelLine {
                    width:parent.width; color:"#ffffff"; font.weight:Font.DemiBold; font.pixelSize:page.beside?29:page.slim?20:24
                    text:page.available ? page.words[0] : page.busy ? "Reading Afterglow…" : "Afterglow is unavailable"
                }
                LabelLine {
                    width:parent.width; visible:!!text; color:"#dbe8f4"; font.pixelSize:page.beside?16:page.slim?13:15
                    text:page.available ? page.words[1] : page.busy ? "" : page.warning || page.saved.text || "Try Refresh, or restart if it stays this way."
                }
                LabelLine {
                    visible:page.available; width:parent.width; color:page.gold; font.pixelSize:page.beside?15:page.slim?13:14; font.weight:Font.DemiBold
                    text:page.worn ? sample.kelvin+" K on your screen" : "When it’s on: "+sample.kelvin+" K"
                }
            }
        }
        ColumnLayout {
            visible:page.available
            x:page.beside ? pane.width+28 : 0; y:page.beside ? pane.y : pane.y+pane.height+18
            width:parent.width-x; spacing:page.slim?10:14
            RowLayout {
                spacing:7
                ControlButton {text:"On";checked:page.saved.state==="warming";Layout.fillWidth:true;Layout.preferredWidth:1;enabled:page.ready;onClicked:page.refresh(["on"])}
                ControlButton {text:"Off";checked:page.saved.state==="off";Layout.fillWidth:true;Layout.preferredWidth:1;enabled:page.ready;onClicked:page.refresh(["off"])}
                ControlButton {
                    text:page.saved.state==="paused"?"Resume":"Pause 1 hour"
                    checked:page.saved.state==="paused"
                    Layout.fillWidth:true;Layout.preferredWidth:1;enabled:page.ready
                    onClicked:page.refresh([page.saved.state==="paused"?"resume":"pause"])
                }
                ControlButton {text:"Always on";Layout.fillWidth:true;Layout.preferredWidth:1;enabled:page.ready;onClicked:page.refresh(["always"])}
            }
            RowLayout {
                LabelLine {text:"Warmth"; Accessible.ignored:true; Layout.preferredWidth:86}
                Strength {
                    id:warmSlider;title:"Warmth";enabled:page.ready;value:30
                    onPressedChanged: if(!pressed && page.ready && value !== page.saved.warmth) page.refresh(["warmth", String(Math.round(value))])
                    onMoved: if(!pressed) warmKey.restart()
                    Timer {id:warmKey;interval:350;onTriggered:if(page.ready && warmSlider.value!==page.saved.warmth)page.refresh(["warmth",String(Math.round(warmSlider.value))])}
                }
                LabelLine {text:Math.round(warmSlider.value)+"%";Accessible.ignored:true;Layout.preferredWidth:45}
            }
            RowLayout {
                spacing:10
                LabelLine {text:"Softness";Accessible.ignored:true;Layout.preferredWidth:86}
                ControlButton {
                    text:"Match warmth";checked:!page.custom;enabled:page.ready
                    onClicked:page.refresh(["softness","matched"])
                }
                Strength {
                    id:softSlider;title:"Softness";enabled:page.ready;value:0
                    onMoved:{page.custom=true;if(!pressed)softKey.restart()}
                    onPressedChanged: if(!pressed && page.ready && page.custom && (value!==page.saved.softness || page.saved.softness_matched))page.refresh(["softness",String(Math.round(value))])
                    Timer {id:softKey;interval:350;onTriggered:if(page.ready && page.custom && (softSlider.value!==page.saved.softness || page.saved.softness_matched))page.refresh(["softness",String(Math.round(softSlider.value))])}
                }
                LabelLine {text:Math.round(softSlider.value)+"%";Accessible.ignored:true;Layout.preferredWidth:45}
            }
            LabelLine {Layout.fillWidth:true;text:"Drag to see it on your whole screen. Let go to save it. Higher softness dims bright colors."}
            Rectangle {Layout.fillWidth:true;Layout.topMargin:6;Layout.bottomMargin:6;implicitHeight:1;color:"#39485d"}
            RowLayout {
                LabelLine {text:"Every evening";font.bold:true;color:"#eaf5ff";font.pixelSize:18}
                ControlButton {
                    text:page.saved.every_evening===true?"Turn off":page.saved.every_evening===false?"Turn on":"Unavailable"
                    Accessible.name:text+" Afterglow every evening"
                    enabled:page.ready;onClicked:page.refresh(["every",page.saved.every_evening?"off":"on"])
                }
                Item {Layout.fillWidth:true}
                ControlButton {text:"Set hours";checked:!page.sunset;onClicked:page.sunset=false}
                ControlButton {text:"Sunset";checked:page.sunset;onClicked:page.sunset=true}
            }
            RowLayout {
                visible:!page.sunset;spacing:9
                LabelLine {text:"From";Accessible.ignored:true}
                Field {id:evening;Layout.preferredWidth:93;enabled:page.ready;maximumLength:10;Accessible.name:"Evening start"}
                LabelLine {text:"to";Accessible.ignored:true}
                Field {id:morning;Layout.preferredWidth:93;enabled:page.ready;maximumLength:10;Accessible.name:"Morning end"}
                ControlButton {
                    text:"Save hours";enabled:page.ready && !!evening.text && !!morning.text
                    onClicked:page.refresh(["times",evening.text,morning.text])
                }
            }
            RowLayout {
                visible:page.sunset; spacing:10
                LabelLine {text:"City · offline"}
                Field {
                    id:city;Layout.fillWidth:true;enabled:page.ready
                    placeholderText:"Start typing a city"
                    maximumLength:150;Accessible.name:"City for sunset times"
                    onTextEdited:{page.lookup++;page.cities=[];lookupDelay.restart()}
                    Timer {
                        id:lookupDelay;interval:140
                        onTriggered:{
                            const job=page.lookup
                            page.run(["cities",city.text],reply=>{
                                if(job!==page.lookup)return
                                page.cities=reply?.choices || []
                                if(page.cities.length){places.open();city.Accessible.announce(page.cities.length+(page.cities.length===1?" city":" cities")+" found")}
                                else places.close()
                            })
                        }
                    }
                    Popup {
                        id:places;parent:city;y:-height;width:city.width;padding:6;focus:false
                        background: Rectangle {color:"#0d1726";border.color:"#76c8ee";radius:6}
                        contentItem:Column {
                            spacing:4
                            Repeater {
                                model:page.cities
                                ControlButton {
                                    required property string modelData
                                    width:city.width-12;text:modelData
                                    onClicked:{city.text=modelData;places.close()}
                                }
                            }
                        }
                    }
                }
                ControlButton {
                    text:"Use sunset";enabled:page.ready && !!city.text
                    onClicked:page.refresh(city.text === page.saved.place?.name ? ["schedule","sun"] : ["place",city.text])
                }
            }
        }
        LabelLine {
            visible:page.available
            width:parent.width;anchors.bottom:parent.bottom;font.pixelSize:14
            text:page.warning || (page.busy?"Saving…":"")
            color:page.warning?"#ffca8e":"#d1e9f7"
            onTextChanged:if (text) Accessible.announce(text)
            maximumLineCount:2;elide:Text.ElideRight
        }
    }
}
