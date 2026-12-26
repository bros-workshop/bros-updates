import QtQuick
import "../adaptive" as A
import "../onepage" as P
import ".." as Studio

// While changes play on the real bar, the settings in `shows` show the bar itself, large. For the others the owner
// supplies both frames of each meter strip. Use the still at rest, then play its sample on hover.
Item {
    id:stage
    property var panel:null
    readonly property bool wide:!!panel?.beside
    readonly property var spot:panel?.shown
    readonly property string ref:spot?.ref||panel?.last||"meter_layout"
    // Where on the bar to look for each setting.
    readonly property var shows:{
        const all={},put=(where,keys)=>keys.split(" ").forEach(k=>all[k]=where)
        put(["left","right"],"profile placement top_margin side_margin corners trim opacity")
        put(["right"],"pill_finish")
        put(["ts_spaces|workspaces"],"workspaces")
        put(["ts_clock|clock|ts_spaces"],"clock_position clock_size clock_style clock_pm")
        put(["ts_io|ts_sys"],"meter_layout history_style sparklines spark_style net_spark meter_style segments values meter_colors")
        put(["ts_sys|left","ts_io"],"rack_split")
        put(["left"],"extra_start weather")
        put(["center"],"app_icon_style extra_center island island_events island_hold_ms island_width bar_height")
        put(["right"],"extra_end power_button show_usage")
        put(["ts_viz|media|ts_media|right"],"viz")
        put(["ts_cell|right"],"show_battery battery_skin battery_hearts battery_pixel battery_colors")
        return all
    }
    // What the bar may not be doing just now, from the owner's pictures of it: which part of the picture.
    readonly property var also:({history_style:Qt.rect(24,84,720,250),battery_skin:Qt.rect(24,186,720,218),
        battery_hearts:Qt.rect(24,186,720,218),battery_pixel:Qt.rect(24,186,720,218),viz:Qt.rect(42,206,684,162),
        pill_finish:Qt.rect(40,92,686,252)})
    readonly property bool more:real&&wide&&frame.height>=195&&(!!media.busy||!!also[ref])
    readonly property bool real:!!panel?.tries&&!!panel.fitting.live&&(moment||!!shows[ref])&&copy.possible
        &&!(preview&&(panel.layout.on_click||[]).includes(ref))&&!(moment&&panel.mute)
    readonly property bool moment:!!panel?.plays.includes(ref)
    readonly property bool toast:moment&&/^(notify|prism)/.test(ref)
    readonly property int drop:toast?150:value==="media"||value==="notifications"||ref==="island_width"||ref==="app_icon_style"?100:50
    readonly property var field:panel?.fields[ref]||({})
    readonly property var saved:panel?.value(ref)
    readonly property bool numeric:["slider","number"].includes(field.type)
    readonly property bool multiple:["order","multi"].includes(field.type)
    readonly property var value:numeric||field.type==="map"||!spot?saved:spot.value
    readonly property var choice:field.choices?.find(c=>c.value===value)
    readonly property var media:choice?.preview||field.preview||({})
    readonly property bool meters:ref==="meter_layout"
    readonly property bool order:ref==="meters"
    readonly property bool colors:ref==="meter_color_overrides"
    readonly property bool timing:["period_ms","chill_factor","idle_seconds"].includes(ref)
    readonly property bool diagram:order||colors||timing
    readonly property var list:Array.isArray(saved)?saved:[]
    readonly property bool preview:!!spot&&multiple?!list.includes(value):value!==saved
    readonly property string title:colors&&spot?.value?panel.label("meters",spot.value):choice?.label||field.label||""
    readonly property string hint:field.notice||choice?.help||field.help||""
    readonly property string still:panel?.app.localUrl(media.idle||media.image)||""
    readonly property string loop:spot&&!panel?.app.calm?panel?.app.localUrl(media.loop||media.anim)||"":""
    readonly property int inset:wide?28:16
    readonly property int navHeight:wide&&height>=510?Math.min(height*.34,184):0
    A.Prism {
        anchors.fill:parent;edge:stage.panel?.glow||"#59dbd9";body:"#0a1828";beam:stage.preview;calm:stage.panel?.app.calm??true
        answer:[stage.panel?.last,stage.panel?.value(stage.panel.last)].join()
    }
    A.Label {
        id:kind;x:stage.inset;y:stage.wide?26:14;width:stage.wide?parent.width-x*2:parent.width*.44
        height:20;font.pixelSize:12;font.weight:Font.Bold;color:stage.panel?.glow||"white"
        text:(stage.preview?"PREVIEW":stage.colors?"PER-METER COLORS":"ON THE BAR")+(stage.choice?"   /   "+(stage.field.label||"").toUpperCase():"")
    }
    A.Label {
        id:name;x:kind.x;y:kind.y+kind.height;width:kind.width;height:stage.wide?44:28
        font.pixelSize:stage.wide?28:19;font.weight:Font.DemiBold
        text:stage.title+(stage.numeric?"  ·  "+stage.panel.label(stage.ref,stage.value):"")
    }
    Item {
        id:frame
        x:stage.wide?stage.inset:parent.width*.47;y:stage.wide?name.y+name.height+6:12
        width:parent.width-x-stage.inset
        height:stage.wide?details.y-y-10:parent.height-24
        readonly property bool compare:stage.wide&&stage.meters&&height>=195
        Rectangle {anchors.fill:parent;radius:7;color:"#111019"}
        P.BarCopy {
            id:copy
            x:stage.wide?10:5;y:x;width:parent.width-2*x
            height:(stage.more||frame.compare?parent.height/2:parent.height)-2*y
            heading:stage.more||frame.compare?"On your bar":""
            panel:stage.panel||({fitting:null});visible:stage.real
            parts:stage.toast?["center"]:stage.shows[stage.ref]||["left"]
            moment:stage.moment;frames:stage.toast?130:stage.moment?40:15
            broad:stage.toast?440:stage.moment?Math.min(480,Number(stage.panel.value("island_width"))||440):240
            deep:stage.drop+(stage.panel?.value("placement")==="floating"?Number(stage.panel.value("top_margin"))||0:0)
        }
        Item {
            visible:stage.more
            x:10;y:parent.height/2;width:parent.width-20;height:parent.height/2-8
            A.Label {
                id:busy;visible:!!stage.media.busy;height:visible?24:0
                text:"Under load";font.pixelSize:14;font.weight:Font.DemiBold
            }
            Image {
                y:busy.height;width:parent.width;height:parent.height-y;fillMode:Image.PreserveAspectFit;mipmap:true
                source:!parent.visible?"":stage.media.busy?stage.panel.app.localUrl(stage.media.busy):stage.still
                sourceClipRect:stage.media.busy?undefined:stage.also[stage.ref]
            }
        }
        // The two rows in the owner's 656 × 168 still use the same scale.
        // Label them separately and keep the loaded example while the first plays.
        Image {
            anchors.fill:parent;visible:frame.compare
            source:visible?stage.panel.app.localUrl(stage.panel.app.ridingDeck.wallpaper||stage.panel.app.rootPath+"/qoopa/assets/house-stock.jpg"):""
            fillMode:Image.PreserveAspectCrop;clip:true;opacity:.46
            sourceSize.width:1000;asynchronous:true
        }
        Repeater {
            model:frame.compare?2:0
            Item {
                required property int index
                x:10;width:frame.width-20;height:Math.min(frame.height/2-8,width*84/656+30)
                y:(frame.height/2-height)/2+index*frame.height/2
                visible:index>0||!stage.real
                A.Label {
                    text:parent.index?"Under load":motion.status===AnimatedImage.Ready?"In motion":"At rest"
                    height:24;font.pixelSize:14;font.weight:Font.DemiBold
                    style:Text.Outline;styleColor:"#10172e"
                }
                Rectangle {
                    y:25;width:parent.width;height:parent.height-y;color:"#111019";radius:5
                    Image {
                        anchors.fill:parent;source:stage.still;fillMode:Image.PreserveAspectFit
                        sourceClipRect:Qt.rect(0,84*index,656,84)
                        visible:index!==0||motion.status!==AnimatedImage.Ready
                        mipmap:true
                    }
                }
            }
        }
        Studio.CandidateRenderer {
            id:render
            studio:stage.panel?.app||({page:{}})
            option:stage.field
            requested:!stage.real&&!!stage.panel&&!!stage.spot&&!stage.diagram&&(stage.numeric||stage.multiple||!stage.still)
            candidate:stage.multiple?(stage.preview?stage.list.concat([stage.value]):stage.list):stage.value
        }
        Image {
            anchors.fill:parent;anchors.margins:6;fillMode:Image.PreserveAspectFit;mipmap:true
            source:stage.diagram||stage.real?"":render.image||stage.still
            visible:!frame.compare&&motion.status!==AnimatedImage.Ready
        }
        // Keep every position legible even in the 72 px compact preview.
        Grid {
            id:sequence
            anchors.centerIn:parent;columns:3;spacing:4
            readonly property var keys:stage.colors?(stage.field.entries||[]).map(e=>e.value)
                :stage.order?render.candidate:[]
            Repeater {
                model:sequence.keys
                Rectangle {
                    id:slot
                    required property string modelData
                    required property int index
                    readonly property bool selected:stage.spot?.value===modelData
                    readonly property var meter:stage.panel.fields.meters?.choices.find(c=>c.value===modelData)
                    width:Math.floor((frame.width-22)/3);height:Math.min(60,Math.floor((frame.height-16)/3))
                    color:selected?"#204151":"#192237";radius:4
                    border.color:selected?stage.panel.glow:"transparent"
                    A.Label {
                        id:tag;x:5;width:parent.width-10
                        height:parent.height>32?parent.height*.65:parent.height
                        text:(stage.order?(slot.index+1)+"  ":"")+((parent.width>144?slot.meter?.label:slot.meter?.aliases?.[0])||"")
                        font.pixelSize:stage.wide?15:12;font.weight:Font.DemiBold
                        color:slot.selected?stage.panel.glow:"#e2edff"
                    }
                    P.MeterStrip {
                        panel:stage.panel;meter:slot.modelData
                        x:parent.height>32?6:stage.order?50:36;width:parent.width-x-6
                        height:Math.min(10,parent.height*.32);y:parent.height>32?tag.height:(parent.height-height)/2
                    }
                }
            }
        }
        Column {
            id:cadence
            anchors.centerIn:parent;visible:stage.timing
            width:parent.width-26;spacing:stage.wide?12:2
            readonly property real seconds:Number(stage.panel?.value("period_ms")||0)/1000
            readonly property real idle:Number(stage.panel?.value("idle_seconds")||0)
            Repeater {
                model:stage.timing?["Regular","Chill","Slow down"]:[]
                Item {
                    required property string modelData
                    required property int index
                    width:parent.width;height:stage.wide?34:19
                    A.Label {
                        text:parent.modelData;height:parent.height;width:parent.width*.47
                        font.pixelSize:stage.wide?17:14
                    }
                    A.Label {
                        anchors.right:parent.right;width:parent.width*.53;height:parent.height
                        horizontalAlignment:Text.AlignRight;font.pixelSize:stage.wide?17:14;font.weight:Font.DemiBold
                        color:parent.index===["period_ms","chill_factor","idle_seconds"].indexOf(stage.ref)?stage.panel.glow:"#c5d6e4"
                        text:parent.index===2?(cadence.idle?"After "+cadence.idle+" s idle":"Never")
                            :"Every "+cadence.seconds*(parent.index?stage.panel.value("chill_factor"):1)+" s"
                    }
                }
            }
        }
        AnimatedImage {
            id:motion
            x:frame.compare?10:6;width:parent.width-2*x
            height:frame.compare?Math.min(parent.height/2-8,width*84/656+30)-25:parent.height-12
            y:frame.compare?(parent.height/2-height+25)/2:6
            fillMode:Image.PreserveAspectFit
            source:stage.real?"":stage.loop;playing:!!source.toString();asynchronous:true
        }
        A.Label {
            anchors.fill:parent;anchors.margins:12;wrapMode:Text.Wrap;horizontalAlignment:Text.AlignHCenter
            visible:!stage.real&&!stage.still&&!render.image&&!stage.loop
            text:render.error||stage.hint||stage.title
        }
    }
    A.Label {
        id:details;x:stage.inset;y:parent.height-stage.navHeight-height-12
        visible:stage.wide;width:parent.width-x*2;height:!stage.wide?0:stage.real?undefined:Math.min(112,parent.height*.2)
        wrapMode:Text.Wrap;maximumLineCount:5;color:"#c2d9e8";fontSizeMode:Text.FixedSize
        text:(stage.meters?"Sample readings.  ":"")+stage.hint
    }
    Grid {
        x:stage.inset;y:parent.height-stage.navHeight;width:parent.width-x*2
        visible:stage.navHeight>0;columns:3;spacing:6
        Repeater {
            model:stage.panel?.layout.groups.length||0
            A.Chip {
                required property int index
                width:Math.floor((parent.width+6)/3)-6;height:Math.max(30,(stage.navHeight-36)/4)
                text:stage.panel.layout.groups[index].title
                picked:index===stage.panel.section
                onClicked:stage.panel.jump(index)
            }
        }
    }
}
