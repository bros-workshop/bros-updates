import QtQuick
import QtQuick.Controls as Controls
import "Home.js" as Home

// The same index serves the desktop map and the larger All controls view.
Item {
    id:directory
    required property var host
    required property var landing
    property bool beside:false
    readonly property var entries:Home.entries(host.studio.pages)
    readonly property int columns:width>=780?3:2
    readonly property var rows:Home.columns(entries,columns)
    readonly property int longest:Math.max(...rows.map(list=>list.length))
    readonly property real gutter:width>700?16:10
    readonly property real step:Math.max(width<740&&height<550?30:24,Math.min(52,Math.floor((height-title.height)/Math.max(1,longest))))
    readonly property bool scrolling:step*longest>view.height
    property string pointed:""
    function button(id) {
        for(let i=0;i<columns;i++){
            const j=rows[i].findIndex(row=>row.id===id)
            if(j>=0)return bands.itemAt(i)?.buttons.itemAt(j)
        }
        return null
    }
    function move(key) {
        if(![Qt.Key_Down,Qt.Key_Up,Qt.Key_Left,Qt.Key_Right].includes(key))return false
        for(let i=0;i<columns;i++){
            const column=bands.itemAt(i)
            for(let j=0;j<rows[i].length;j++){
                if(!column.buttons.itemAt(j)?.activeFocus)continue
                const across=key===Qt.Key_Left||key===Qt.Key_Right
                const direction=key===Qt.Key_Left||key===Qt.Key_Up?-1:1
                const target=Math.max(0,Math.min(columns-1,i+(across?direction:0)))
                let n=Math.min(rows[target].length-1,j+(across?0:direction))
                if(rows[target][n]?.header)n+=across?1:direction
                if(rows[target][n]?.id)bands.itemAt(target).buttons.itemAt(n).forceActiveFocus()
                return true
            }
        }
        button("longboard")?.forceActiveFocus()
        return true
    }
    Label {
        id:title
        height:directory.beside?Math.min(30,Math.max(24,heightForTitle)):40
        readonly property int heightForTitle:directory.height-24*directory.longest;width:parent.width
        text:(directory.beside?"ALL CONTROLS":"All controls")+"   ·   "+Object.keys(directory.entries).length
        color:directory.beside?"#9abbd0":"#ecf8ff"
        font.pixelSize:directory.beside?12:23;font.letterSpacing:directory.beside?1.3:0;font.weight:Font.DemiBold
    }
    Label {
        anchors.right:parent.right;height:title.height;width:parent.width*.43
        color:"#9abbd0";horizontalAlignment:Text.AlignRight;font.pixelSize:12
        text:directory.scrolling?(view.atYEnd?"Back to the top   ↑":"Scroll for more   ↓"):""
    }
    Flickable {
        id:view;y:title.height;width:parent.width;height:parent.height-y;clip:true
        contentWidth:width;contentHeight:directory.step*directory.longest
        boundsBehavior:Flickable.StopAtBounds
        Controls.ScrollBar.vertical:Controls.ScrollBar {policy:directory.scrolling?Controls.ScrollBar.AlwaysOn:Controls.ScrollBar.AlwaysOff}
        Repeater {
            id:bands;model:directory.columns
            Item {
                id:band
                required property int index
                property alias buttons:buttons
                readonly property var rows:directory.rows[index]||[]
                width:Math.floor((view.width-(directory.scrolling?13:0)+directory.gutter)/directory.columns)-directory.gutter
                x:index*(width+directory.gutter);height:view.contentHeight
                Repeater {
                    id:buttons;model:band.rows.length
                    Controls.AbstractButton {
                        id:entry
                        required property int index
                        readonly property var row:band.rows[index]||({})
                        readonly property bool heading:!!row.header
                        readonly property bool fresh:!!row.id&&directory.landing.fresh(row.id)
                        readonly property bool lit:!heading&&(hovered||activeFocus||directory.landing.pointed===row.id)
                        readonly property bool bar:row.id==="topshelf"
                        readonly property string saved:directory.landing.summary(row.id)
                        objectName:"destination-"+(row.id||row.header)
                        Accessible.name:heading?row.header:[row.title,saved].filter(Boolean).join(", ")
                        Accessible.role:heading?Accessible.Heading:Accessible.Button
                        enabled:!heading;hoverEnabled:!heading;activeFocusOnTab:!heading
                        HoverHandler {cursorShape:Qt.PointingHandCursor}
                        y:index*height;width:band.width;height:directory.step;padding:0
                        onHoveredChanged:directory.pointed=hovered?row.id:""
                        onActiveFocusChanged:if(activeFocus){
                            view.contentY=Math.max(0,Math.min(y,Math.max(view.contentY,y+height-view.height)))
                        }
                        Keys.onReturnPressed:click()
                        Keys.onEnterPressed:click()
                        onClicked:directory.host.openPage(row.id)
                        background:Rectangle {
                            color:entry.lit?"#263f54":entry.bar?"#24ffc460":"transparent"
                            border.width:entry.activeFocus?2:0;border.color:"#b2fcff"
                            Rectangle {anchors.bottom:parent.bottom;width:parent.width;height:1;color:entry.heading?"#285864":"#1b3246"}
                            Rectangle {visible:entry.bar||entry.lit;width:2;height:parent.height;color:entry.bar?"#ffd380":"#62e6e0"}
                        }
                        contentItem:Item {
                            Mark {id:icon;visible:!entry.heading;name:entry.row.icon||"";width:Math.min(32,entry.height);height:width;anchors.verticalCenter:parent.verticalCenter}
                            Label {
                                id:name;x:entry.heading?2:icon.width+1;height:parent.height
                                width:Math.min(implicitWidth,parent.width-x-(badge.visible?41:3))
                                font.pixelSize:entry.heading?11:entry.height>=35?15:14;font.weight:Font.DemiBold
                                font.letterSpacing:entry.heading?1.4:0
                                color:entry.heading?"#69e3d9":entry.bar?"#ffe6b1":"#eef7ff"
                                text:entry.heading?entry.row.header.toUpperCase():entry.row.title||""
                            }
                            Rectangle {
                                id:badge;x:name.x+name.width+6;anchors.verticalCenter:parent.verticalCenter
                                width:visible?33:0;height:15;visible:entry.fresh&&name.implicitWidth+name.x+42<=parent.width;color:"#ffcf77";radius:2
                                Label {anchors.centerIn:parent;font.pixelSize:10;font.bold:true;color:"#101725";text:"NEW"}
                            }
                            Label {
                                id:aside;x:badge.x+badge.width+4;width:Math.max(0,parent.width-x-5);height:parent.height
                                visible:!entry.heading&&width>=implicitWidth
                                text:entry.saved
                                font.pixelSize:12;color:entry.lit?"#a3f8f2":"#a1bed5";horizontalAlignment:Text.AlignRight
                            }
                        }
                    }
                }
            }
        }
    }
}
