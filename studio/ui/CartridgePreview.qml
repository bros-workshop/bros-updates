import QtQuick
import "StudioRoutes.js" as Routes
import "adaptive" as A

// The same setting can be highlighted from another page in Search.
Item {
    id:art
    required property var studio
    required property var page
    required property var option
    required property var candidate
    property string suppliedImage:""
    property bool previewGroup:false
    readonly property bool group:option.key==="arcade.sound"
    readonly property var audio:{
        studio.revision
        return Routes.arcadeAudio(page)
    }
    readonly property bool level:option.key==="arcade.cartridges.volume"
    readonly property bool known:!!audio&&candidate!==undefined
    readonly property bool muted:known&&!group&&(!(level?audio.cartridges:candidate)||(level?candidate:audio.volume.current)===0)
    readonly property string supplied:known&&!muted?suppliedImage:""
    readonly property bool fresh:!!frames.image&&frames.submitted===frames.request&&!frames.busy
    readonly property bool ready:group?known:image.status===Image.Ready&&(!!supplied||fresh)
    property alias paintedHeight:image.paintedHeight
    property alias paintedWidth:image.paintedWidth
    property alias source:image.source

    Image {
        id:image;anchors.fill:parent;visible:!art.group
        fillMode:Image.PreserveAspectFit
        asynchronous:true;mipmap:true
        // Never leave a ringing speaker visible while a muted frame is loading.
        source:art.group?"":art.supplied||(art.fresh?frames.image:art.muted?"":art.studio.localUrl(art.option.preview?.image))
    }
    CandidateRenderer {
        id:frames
        studio:art.studio;pageId:"arcade"
        // The cartridge owner's zero frame has both a muted speaker and an
        // unlit meter. Keep the selected number on the slider, even when off.
        option:art.muted?art.audio.volume:art.option
        candidate:art.muted?0:art.candidate
        requested:art.visible&&art.known&&!art.group&&!art.supplied
    }

    Column {
        visible:art.group&&art.known
        anchors.centerIn:parent
        width:Math.min(408,parent.width-24);spacing:6
        Repeater {
            model:art.group&&art.known?["Other games","Bruddy Survivors","Cartridges"]:[]
            delegate:Rectangle {
                id:row
                required property int index
                required property string modelData
                readonly property bool on:art.previewGroup?art.candidate:[art.audio.games,art.audio.survivors,art.audio.cartridges][index]
                readonly property bool quiet:index===2&&on&&art.audio.volume.current===0
                readonly property color tint:quiet?"#ffc28c":on?"#68f2d9":"#a8bbd0"
                width:parent.width;height:Math.min(64,(art.height-12)/3)
                color:"#c70d1d2e";radius:7
                Rectangle {
                    x:0;y:6;height:parent.height-12;width:3;color:row.tint
                }
                A.Label {
                    x:14;width:stateText.x-x-8;height:parent.height
                    text:row.modelData;font.pixelSize:row.height>45?19:15;font.weight:Font.DemiBold
                }
                A.Label {
                    id:stateText
                    anchors.right:parent.right;anchors.rightMargin:14;height:parent.height
                    readonly property bool stacked:row.quiet&&row.width<230
                    text:stacked?"On\nVolume 0":row.quiet?"On · Volume 0":row.on?"On":"Off"
                    horizontalAlignment:Text.AlignRight
                    font.pixelSize:stacked?12:row.height>45?18:14;font.weight:Font.Bold;color:row.tint
                }
            }
        }
    }
}
