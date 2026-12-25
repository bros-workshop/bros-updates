import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Quickshell
import Quickshell.Io

FocusScope {
    id: page
    signal backRequested()
    signal navigateRequested(string page, string key)
    property var saved: ({})
    property var curve: []
    property string warning: ""
    property bool busy: false
    property bool sunset: false
    property bool custom: false
    property int lookup: 0
    property var cities: []
    readonly property bool slim: width < 860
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
                warning = error || "Afterglow didn’t answer. Check the desktop service."
                // A rejected edit may be a bad time or a lost service. Reread
                // before offering another change, without retrying the edit.
                if (args[0] !== "read") refresh(["read"], warning)
                else {
                    saved = ({})
                    warning = "Couldn’t read the night light settings. Check the desktop service and try Refresh."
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
    component LabelLine: Text {
        color:"#c5d6e9";font.family:"Inter";font.pixelSize:page.slim?13:14
        textFormat:Text.PlainText;wrapMode:Text.WordWrap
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
    ColumnLayout {
        anchors.fill:parent; anchors.margins:page.slim?15:23;spacing:page.slim?9:13
        RowLayout {
            spacing:13
            ControlButton { text:"‹  Back";onClicked:page.backRequested() }
            Column {
                LabelLine {text:"Afterglow";font.pixelSize:24;font.bold:true;color:"#f6f7ff"}
                LabelLine {text:"Night light"}
            }
            Item {Layout.fillWidth:true}
            ControlButton {text:"On this Deck  ›";onClicked:page.navigateRequested("longboard","noctalia.nightlight")}
            ControlButton {text:"Refresh";enabled:!page.busy;onClicked:page.refresh(["read"])}
        }
        Item {
            visible: !page.available
            Layout.fillWidth:true; Layout.fillHeight:true
            Glass { anchors.fill:parent; large:true; accent:"#98aec8" }
            Column {
                anchors.centerIn:parent; width:Math.min(460,parent.width-48); spacing:16
                SignalArt {
                    anchors.horizontalCenter:parent.horizontalCenter
                    width:112; height:104; name:"afterglow"; active:false
                }
                LabelLine {
                    width:parent.width; horizontalAlignment:Text.AlignHCenter
                    font.pixelSize:21; font.bold:true; color:"#f6f7ff"
                    text:page.busy ? "Reading Afterglow…" : "Afterglow is unavailable"
                }
                LabelLine {
                    visible:!page.busy; width:parent.width; horizontalAlignment:Text.AlignHCenter
                    text:page.warning || page.saved.text || "Check the desktop service and try Refresh."
                }
            }
        }
        GridLayout {
            visible:page.available
            columns:page.slim?1:2;rowSpacing:9; columnSpacing:23
            Layout.fillWidth:true;Layout.fillHeight:true
            Item {
                Layout.fillWidth:true; Layout.fillHeight:true; Layout.preferredWidth:540
                Layout.minimumHeight:page.slim?117:186
                Glass {anchors.fill:parent;large:true;accent:"#ffae66"}
                NightSample {
                    anchors.fill:parent;anchors.margins:9;curve:page.curve
                    warmth:Math.round(warmSlider.value);softness:page.custom?Math.round(softSlider.value):-1
                    id:sample
                }
                Rectangle {
                    x:17;y:16;width:caption.implicitWidth+20;height:27;radius:5;color:"#cf101b30"
                    LabelLine {id:caption;anchors.centerIn:parent;text:"Preview" + (page.curve.length ? "   ·   "+sample.kelvin+" K" : "");font.pixelSize:12;color:"#ebf7ff"}
                }
            }
            ColumnLayout {
                Layout.fillWidth:true;Layout.preferredWidth:500;spacing:page.slim?5:9
                RowLayout {
                    spacing:7
                    ControlButton {text:"On";checked:page.saved.state==="warming";Layout.fillWidth:true;enabled:page.ready;onClicked:page.refresh(["on"])}
                    ControlButton {text:"Off";checked:page.saved.state==="off";Layout.fillWidth:true;enabled:page.ready;onClicked:page.refresh(["off"])}
                    ControlButton {
                        text:page.saved.state==="paused"?"Resume":"Pause 1 hour"
                        checked:page.saved.state==="paused"
                        Layout.fillWidth:true;enabled:page.ready
                        onClicked:page.refresh([page.saved.state==="paused"?"resume":"pause"])
                    }
                    ControlButton {text:"Always on";Layout.fillWidth:true;enabled:page.ready;onClicked:page.refresh(["always"])}
                }
                RowLayout {
                    LabelLine {text:"Warmth"; Layout.preferredWidth:86}
                    Strength {
                        id:warmSlider;title:"Warmth";enabled:page.ready;value:30
                        onPressedChanged: if(!pressed && page.ready && value !== page.saved.warmth) page.refresh(["warmth", String(Math.round(value))])
                        onMoved: if(!pressed) warmKey.restart()
                        Timer {id:warmKey;interval:350;onTriggered:if(page.ready && warmSlider.value!==page.saved.warmth)page.refresh(["warmth",String(Math.round(warmSlider.value))])}
                    }
                    LabelLine {text:Math.round(warmSlider.value)+"%";Layout.preferredWidth:45}
                }
                RowLayout {
                    spacing:10
                    LabelLine {text:"Softness";Layout.preferredWidth:86}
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
                    LabelLine {text:Math.round(softSlider.value)+"%";Layout.preferredWidth:45}
                }
                LabelLine {Layout.fillWidth:true;text:"Drag to preview here. Release to save. Higher softness dims bright colors."}
            }
        }
        Rectangle {visible:page.available;Layout.fillWidth:true;implicitHeight:1;color:"#39485d"}
        RowLayout {
            visible:page.available
            LabelLine {text:"Every evening";font.bold:true;color:"#eaf5ff";font.pixelSize:16}
            ControlButton {
                text:page.saved.every_evening===true?"Turn off":page.saved.every_evening===false?"Turn on":"Unavailable"
                enabled:page.ready;onClicked:page.refresh(["every",page.saved.every_evening?"off":"on"])
            }
            Item {Layout.fillWidth:true}
            ControlButton {text:"Set hours";checked:!page.sunset;onClicked:page.sunset=false}
            ControlButton {text:"Sunset";checked:page.sunset;onClicked:page.sunset=true}
        }
        RowLayout {
            visible:page.available && !page.sunset;spacing:9
            LabelLine {text:"From"}
            Field {id:evening;Layout.preferredWidth:93;enabled:page.ready;maximumLength:10;Accessible.name:"Evening start"}
            LabelLine {text:"to"}
            Field {id:morning;Layout.preferredWidth:93;enabled:page.ready;maximumLength:10;Accessible.name:"Morning end"}
            ControlButton {
                text:"Save hours";enabled:page.ready && !!evening.text && !!morning.text
                onClicked:page.refresh(["times",evening.text,morning.text])
            }
        }
        RowLayout {
            visible:page.available && page.sunset; spacing:10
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
                            if(page.cities.length)places.open()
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
        LabelLine {
            visible:page.available
            Layout.fillWidth:true;Layout.preferredHeight:34
            text:page.warning || (page.busy?"Reading Afterglow…":page.saved.text || page.saved.label || "")
            color:page.warning?"#ffca8e":"#d1e9f7"
            maximumLineCount:2;elide:Text.ElideRight
        }
    }
}
