import QtQuick
import "../Nav.js" as Nav
import "../StudioRoutes.js" as Routes

// Every setting of the open page. One click moves the editor to another one.
Item {
    id:list
    required property var host
    required property var rows
    readonly property bool strip:height<60
    readonly property bool arcade:host.studio.page.id==="arcade"
    readonly property var audio:{
        host.studio.revision
        return arcade?Routes.arcadeAudio(host.studio.page):null
    }
    readonly property string here:host.studio.page.id+"."+host.studio.option.key
    // Saves replace the rows. Keep the same delegates, and the place in the list.
    readonly property int count:rows.length
    function follow(){
        const at=rows.findIndex(r=>r.id===here)
        if(at>=0)view.positionViewAtIndex(at,arcade&&strip?ListView.Center:ListView.Contain)
    }
    onHereChanged:Qt.callLater(follow)
    onCountChanged:Qt.callLater(follow)
    onStripChanged:if(arcade)Qt.callLater(follow)
    onWidthChanged:if(arcade&&strip)Qt.callLater(follow)
    ListView {
        id:view
        anchors.fill:parent
        orientation:list.strip?ListView.Horizontal:ListView.Vertical
        spacing:list.strip?6:3;clip:true;boundsBehavior:Flickable.StopAtBounds
        snapMode:list.arcade&&list.strip?ListView.SnapToItem:ListView.NoSnap
        model:list.visible?list.count:0
        delegate:Column {
            id:entry
            required property int index
            readonly property var row:list.rows[index]||({page:{},setting:{}})
            readonly property string group:index&&list.rows[index-1]?.group===row.group?"":row.group||""
            readonly property bool away:list.host.route(row.page,row.setting)!==list.host.product.toLowerCase()
            width:list.strip?face.width:view.width
            Label {
                visible:!list.strip&&!!entry.group;height:visible?(entry.index?34:26):0;width:parent.width;x:10
                verticalAlignment:Text.AlignBottom;bottomPadding:5
                text:entry.group;font.pixelSize:13;font.weight:Font.Bold;color:"#8fb4c6"
            }
            Chip {
                id:face
                readonly property string saved:{
                    list.host.studio.revision
                    const setting=entry.row.setting
                    if(list.arcade){
                        const audio=list.audio
                        if(setting.key==="arcade.sound"&&audio?.mixed)return "Mixed"
                        if(setting.key==="arcade.numbers"&&["on","off"].includes(setting.current))
                            return setting.current==="on"?"On":"Off"
                        if(setting.key==="arcade.cartridges.volume"&&audio&&(!audio.cartridges||audio.volume.current===0))
                            return audio.volume.current+" · Muted"
                        if(setting.key==="arcade.cartridges.sound"&&audio?.cartridges&&audio.volume.current===0)
                            return "On · Volume 0"
                    }
                    return setting.key?Nav.currentLabel(setting):""
                }
                quiet:!list.strip
                width:list.strip?(list.arcade?(view.width-2*view.spacing)/3:Math.min(220,name.implicitWidth+28)):view.width
                height:list.strip?36:saved?46:36
                picked:entry.row.id===list.here
                Accessible.name:(entry.row.setting.label||"")+(saved?", "+saved:"")
                enabled:!list.host.writing
                opacity:1
                contentItem:Item {
                    Label {
                        id:name;x:5;width:parent.width-10;height:face.saved&&!list.strip?20:parent.height
                        text:(entry.row.setting.short_label||entry.row.setting.label||"")+(entry.away?"  ↗":"")
                        font.pixelSize:14;font.weight:Font.DemiBold;color:face.picked?face.accent:"#e2eef8"
                    }
                    Label {
                        visible:!list.strip&&!!face.saved;x:5;y:19;width:parent.width-10;height:17
                        text:face.saved;font.pixelSize:12;color:"#96b5c6"
                    }
                }
                onClicked:list.host.open(Object.assign({},entry.row,{choice:null}))
            }
        }
    }
    Rectangle {visible:!list.strip;anchors.right:parent.right;anchors.rightMargin:-8;width:1;height:parent.height;color:"#1d3145"}
}
