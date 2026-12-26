import QtQuick
import "../Nav.js" as Nav
import "../Groups.js" as Groups

// The other settings of the page under its picture, each with what it is set to now. The picked thing's own come first,
// then the ones that always count. One click goes there.
Item {
    id:beside
    required property var host
    property color color:"#63f6f5"
    readonly property var app:host.studio
    readonly property var shape:{
        app.revision
        app.moves
        return Groups.arrange(app.page,host.siblings,"",app.option.key||"")
    }
    readonly property var lead:shape.lead?.counts!==false?shape.lead:null
    readonly property var rows:{
        const mine=lead?.rows||[], fixed=shape.pinned, rest=host.siblings
        const all=mine.concat(fixed,rest).filter((r,at,list)=>r.setting.key!==app.option.key&&r.setting.type!=="action"
            &&(!r.belongs||r.belongs.counts)&&list.findIndex(x=>x.id===r.id)===at)
        return all
    }
    readonly property int across:Math.max(2,Math.floor((width+8)/250))
    readonly property int down:Math.max(1,Math.min(3,Math.floor((height+8)/80)))
    readonly property int fits:across*down
    Grid {
        width:parent.width;columns:beside.across;spacing:8
        Repeater {
            model:Math.min(beside.fits,beside.rows.length)
            Chip {
                id:card
                required property int index
                readonly property var row:beside.rows[index]||({setting:{}})
                readonly property var setting:row.setting
                readonly property string value:{beside.app.revision;beside.app.moves;return setting.key?Nav.currentLabel(setting):""}
                readonly property var choice:{beside.app.revision;beside.app.moves;return setting.choices?Nav.currentChoice(setting):null}
                readonly property var shown:choice?.preview||({})
                readonly property string picture:beside.app.localUrl(shown.tile||shown.idle||shown.image)
                readonly property bool measured:setting.max!==undefined&&typeof setting.current==="number"
                readonly property var held:{beside.app.revision;beside.app.moves;return setting.key?Nav.dots(setting).slice(0,8):[]}
                readonly property color tone:choice?.color||row.belongs?.color||beside.color
                width:Math.floor((beside.width+8)/beside.across)-8;height:72;padding:0
                enabled:!beside.host.writing;accent:tone
                Accessible.name:(setting.label||"")+(value?", "+value:"")
                onClicked:beside.host.open(Object.assign({},row,{choice:null}))
                contentItem:Item {
                    Image {
                        id:art;visible:!!card.picture;x:5;y:5;width:Math.round(height*16/9);height:parent.height-10
                        source:card.picture;asynchronous:true;mipmap:true;sourceSize.width:220;fillMode:Image.PreserveAspectCrop;clip:true
                    }
                    Label {
                        id:name;x:art.visible?art.width+17:14;y:art.visible||bar.visible||dots.visible?13:14;width:parent.width-x-(card.measured?worth.implicitWidth+20:10);height:21
                        text:card.setting.short_label||card.setting.label||"";font.pixelSize:14;font.weight:Font.DemiBold;color:"#e2eef8"
                    }
                    Label {
                        id:worth;visible:!!card.value&&!dots.visible
                        x:card.measured?parent.width-implicitWidth-14:name.x;y:card.measured?name.y:name.y+21;width:card.measured?implicitWidth:parent.width-x-10;height:21
                        text:card.value;font.pixelSize:13;color:card.measured||card.choice?.color?Qt.lighter(card.tone,1.15):"#a7ccdb"
                    }
                    Item {
                        id:bar;visible:card.measured;x:14;y:45;width:parent.width-28;height:6
                        Rectangle {anchors.fill:parent;radius:3;color:"#0b1a2b"}
                        Rectangle {
                            readonly property real part:card.measured?(card.setting.stops?Nav.place(card.setting,card.setting.current)/Math.max(1,card.setting.stops.length-1)
                                :(card.setting.current-(card.setting.min||0))/Math.max(1e-6,card.setting.max-(card.setting.min||0))):0
                            width:Math.max(6,parent.width*Math.max(0,Math.min(1,part)));height:parent.height;radius:3
                            gradient:Gradient {
                                orientation:Gradient.Horizontal
                                GradientStop {position:0;color:Qt.alpha(card.tone,.45)}
                                GradientStop {position:1;color:card.tone}
                            }
                        }
                    }
                    Row {
                        id:dots;visible:card.held.length>0;x:name.x;y:name.y+25;spacing:4
                        Repeater {model:card.held;Rectangle {required property string modelData;width:14;height:14;radius:7;color:modelData;border.width:1;border.color:"#40ffffff"}}
                    }
                }
            }
        }
    }
}
