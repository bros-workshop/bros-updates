import QtQuick
import QtQuick.Controls
import "adaptive" as A

// TL;DR: the sections of the update notes. Picking one takes the notes there, and the one being read is marked.
// Beside the notes each header has its short line. Above them, in a small window, the headers stand alone.
Item {
    id:tldr
    required property var blocks
    required property var sections
    required property int current
    required property bool beside
    required property bool calm
    property real type:1
    readonly property bool tight:width<360
    readonly property int size:beside?(tight?16:18*type):13
    signal picked(int n)
    property int cursor:current
    readonly property int titled:beside?Math.round(40*type):0
    // Short lists breathe. Long ones close up before they scroll.
    readonly property int air:beside?Math.max(14,Math.min(32*type,(height-titled)/Math.max(1,entries.length)-(tight?62:47*type))):0
    implicitHeight:titled+items.height
    // A release somebody skipped names itself above its own sections.
    readonly property var entries:sections.reduce((all,s,n)=>{
        if(blocks.length>1&&(!n||sections[n-1].block!==s.block))
            all.push({name:blocks[s.block].rows.find(r=>r[0]==="title")?.[2]||blocks[s.block].tag})
        return all.concat({n:n,heading:s.heading,short:s.short})
    },[])
    function entry(n){return rows.itemAt(entries.findIndex(e=>e.n===n))}
    // The list follows the reader when it is longer than its place.
    function follow(n){
        const row=entry(n)
        if(!row||!list.interactive)return
        const y=Math.max(row.y+row.height+24-list.height,Math.min(list.contentY,row.y-24))
        list.contentY=Math.max(0,Math.min(list.contentHeight-list.height,y))
    }
    function step(by){cursor=Math.max(0,Math.min(sections.length-1,cursor+by));follow(cursor)}
    onCurrentChanged:{cursor=current;follow(current)}
    onHeightChanged:soon.restart()
    Timer {id:soon;interval:0;onTriggered:tldr.follow(tldr.current)}
    activeFocusOnTab:visible
    Accessible.role:Accessible.List;Accessible.name:"TL;DR, the sections of these notes"
    Keys.onPressed:event=>{
        const by={[Qt.Key_Down]:1,[Qt.Key_Right]:1,[Qt.Key_Up]:-1,[Qt.Key_Left]:-1,[Qt.Key_Home]:-sections.length,[Qt.Key_End]:sections.length}[event.key]
        if(by)step(by)
        else if([Qt.Key_Return,Qt.Key_Enter,Qt.Key_Space].includes(event.key))picked(cursor)
        else return
        event.accepted=true
    }
    MouseArea {  // At the end of a long list the wheel stops, and the notes stay.
        anchors.fill:parent;enabled:list.interactive;acceptedButtons:Qt.NoButton
        onWheel:wheel=>wheel.accepted=true
    }
    A.Label {
        visible:tldr.beside
        x:22;width:parent.width-x;height:implicitHeight
        lineHeight:1.2;font.pixelSize:15*tldr.type;font.weight:Font.DemiBold;color:"#92e6ed";text:"TL;DR"
    }
    Flickable {
        id:list;objectName:"update-tldr-list"
        y:tldr.titled;width:parent.width;height:parent.height-y
        clip:true;boundsBehavior:Flickable.StopAtBounds
        contentWidth:width;contentHeight:items.height
        // When everything fits, the wheel belongs to the notes.
        interactive:contentHeight>height+1
        ScrollBar.vertical:ScrollBar {policy:list.interactive?ScrollBar.AsNeeded:ScrollBar.AlwaysOff}
        Behavior on contentY {enabled:!tldr.calm&&!list.moving;NumberAnimation {duration:220;easing.type:Easing.OutCubic}}
        Rectangle {
            visible:tldr.beside
            y:tldr.air/2;width:1;height:items.height-tldr.air;color:"#2b4a60"
        }
        Rectangle {
            readonly property var row:{tldr.entries;items.height;return tldr.entry(tldr.current)}
            visible:tldr.beside&&!!row
            x:-1;width:3;radius:2;color:"#63f6f5"
            y:(row?.y??0)+tldr.air/2;height:(row?.height??0)-tldr.air
            Behavior on y {enabled:!tldr.calm;NumberAnimation {duration:220;easing.type:Easing.OutCubic}}
            Behavior on height {enabled:!tldr.calm;NumberAnimation {duration:220;easing.type:Easing.OutCubic}}
        }
        Flow {
            id:items
            x:tldr.beside?0:-9
            width:list.width-x-(list.interactive?12:0)
            spacing:tldr.beside?0:4
            A.Label {
                visible:!tldr.beside
                leftPadding:9;width:implicitWidth+6;height:30;font.pixelSize:14;font.weight:Font.DemiBold;color:"#92e6ed";text:"TL;DR"
            }
            Repeater {
                id:rows
                model:tldr.entries
                AbstractButton {
                    id:row
                    required property var modelData
                    required property int index
                    readonly property bool name:modelData.name!==undefined
                    readonly property bool marked:!name&&modelData.n===tldr.current
                    readonly property bool ringed:!name&&tldr.activeFocus&&modelData.n===tldr.cursor
                    enabled:!name;hoverEnabled:!name;focusPolicy:Qt.NoFocus
                    width:tldr.beside?items.width:Math.min(items.width,Math.ceil(head.implicitWidth)+(name?14:18))
                    height:tldr.beside?words.height+(name?14:tldr.air):30
                    text:name?modelData.name:modelData.heading
                    // A row half past the edge fades instead of being cut.
                    readonly property real shown:list.interactive?(Math.min(y+height,list.contentY+list.height)-Math.max(y,list.contentY))/height:1
                    opacity:Math.max(0,Math.min(1,shown*2-1))
                    Accessible.role:name?Accessible.StaticText:Accessible.Link
                    Accessible.name:text;Accessible.description:modelData.short||""
                    onClicked:tldr.picked(modelData.n)
                    HoverHandler {enabled:!row.name;cursorShape:Qt.PointingHandCursor}
                    background:Rectangle {
                        anchors.fill:parent;anchors.leftMargin:tldr.beside?8:0
                        radius:6;color:row.down?"#2463f6f5":row.hovered?"#1463f6f5":"transparent"
                        border.width:row.ringed?2:!tldr.beside&&row.marked?1:0
                        border.color:row.ringed?"white":"#8063f6f5"
                    }
                    contentItem:Item {
                        Column {
                            id:words
                            x:tldr.beside?22:row.name?4:9;width:parent.width-x-(tldr.beside?12:0)
                            anchors.verticalCenter:parent.verticalCenter
                            spacing:2
                            A.Label {
                                id:head
                                width:parent.width;height:implicitHeight
                                fontSizeMode:Text.FixedSize;wrapMode:tldr.beside?Text.Wrap:Text.NoWrap
                                font.pixelSize:row.name?Math.round(tldr.size*.8):tldr.size;font.weight:Font.DemiBold
                                color:row.name?"#92e6ed":row.marked?"#83f3da":row.hovered?"white":"#dcecf6"
                                text:row.text
                            }
                            A.Label {
                                visible:tldr.beside&&!!text
                                width:parent.width;height:implicitHeight
                                fontSizeMode:Text.FixedSize;wrapMode:Text.Wrap;elide:Text.ElideNone;lineHeight:1.15
                                font.pixelSize:tldr.size-2;color:row.marked?"#d9ebf5":"#a9c3d4"
                                text:row.modelData.short||""
                            }
                        }
                    }
                }
            }
        }
    }
}
