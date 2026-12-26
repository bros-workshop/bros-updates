import QtQuick
import QtQuick.Controls
import "../adaptive" as A

AbstractButton {
    id:tile
    required property var panel
    required property string ref
    required property var value
    property string picture:""
    property string help:""
    // A line under the name, for choices that differ in more than their picture.
    property string note:""
    readonly property int noteHeight:!note?0:width<290?40:22
    property bool kept:false
    property bool multiple:false
    property bool playable:false
    property bool recommended:false
    readonly property bool meter:panel.bar&&ref==="meters"
    property int artHeight:80
    signal step(int by)
    height:artHeight+(multiple?41:31)+noteHeight;hoverEnabled:true;activeFocusOnTab:multiple||kept||activeFocus||!panel.value(ref)
    HoverHandler {cursorShape:Qt.PointingHandCursor}
    Accessible.role:multiple?Accessible.CheckBox:Accessible.RadioButton
    Accessible.name:(panel.fields[ref]?.label||"")+", "+text
    Accessible.description:(recommended?"Recommended. ":"")+help;Accessible.checked:kept
    onHoveredChanged:panel.point(ref,value,hovered)
    onActiveFocusChanged:{
        if(activeFocus)panel.show(tile)
        panel.tab(ref,value,activeFocus&&visualFocus)
    }
    onClicked:{
        const list=panel.value(ref)||[]
        const next=multiple?(kept?list.filter(v=>v!==value):list.concat([value])):value
        panel.set(ref,next)
        if(!hovered)panel.tap(ref,value)
    }
    Keys.onReturnPressed:click()
    Keys.onLeftPressed:step(-1)
    Keys.onRightPressed:step(1)
    Keys.onUpPressed:step(-2)
    Keys.onDownPressed:step(2)
    scale:down?.975:1
    background:Rectangle {
        radius:9;color:tile.kept?"#18334a":tile.hovered?"#1a2e45":"#101f33"
        border.width:tile.visualFocus||tile.kept?2:1
        border.color:tile.visualFocus?"white":tile.kept?tile.panel.glow:tile.hovered?"#6b92a8":"#22374c"
    }
    contentItem:Item {
        Image {
            id:art;x:4;y:4;z:1;width:parent.width-8;height:tile.artHeight-4
            source:tile.meter?"":tile.picture;sourceSize.width:440;fillMode:Image.PreserveAspectFit
            asynchronous:true;mipmap:true
        }
        Rectangle {anchors.fill:art;radius:6;color:"#17162b"}
        Loader {
            active:tile.meter;anchors.fill:art
            sourceComponent:Item {
                readonly property var sample:({cpu:["42%",.42],gpu:["26%",.26],ram:["4.0 G",.63],
                    swap:["12%",.12],temp:["72°",.57],gputemp:["62°",.41],disk:["73%",.73],
                    net:["↓ 550 K",.38],watts:["10 W",.32]})[tile.value]
                A.Label {
                    x:6;width:parent.width-30;height:parent.height*.65
                    text:parent.sample?.[0]||"";font.pixelSize:Math.min(21,parent.height*.42);font.weight:Font.Bold
                }
                MeterStrip {
                    panel:tile.panel;meter:tile.value;level:parent.sample?.[1]||0
                    x:6;width:parent.width-12;y:parent.height*.66;height:parent.height*.22
                }
            }
        }
        A.Label {
            x:6;y:tile.artHeight+1;width:parent.width-12;height:tile.multiple?38:28
            wrapMode:tile.multiple?Text.Wrap:Text.NoWrap;maximumLineCount:tile.multiple?2:1
            horizontalAlignment:Text.AlignHCenter;text:(tile.recommended?"★  ":"")+tile.text;font.pixelSize:14
            font.weight:tile.kept?Font.Bold:Font.DemiBold;color:tile.kept?tile.panel.glow:"#dcebf5"
        }
        A.Label {
            visible:!!tile.note;x:8;y:tile.artHeight+29;width:parent.width-16;height:tile.noteHeight-4
            text:tile.note;font.pixelSize:13;fontSizeMode:Text.FixedSize;color:"#a9c6d6";wrapMode:Text.Wrap;maximumLineCount:2
            horizontalAlignment:Text.AlignHCenter;verticalAlignment:Text.AlignTop
        }
        Rectangle {
            visible:tile.kept;z:2;x:parent.width-25;y:8;width:18;height:18;radius:9;color:tile.panel.glow
            A.Label {anchors.centerIn:parent;text:"✓";color:"#081322";font.pixelSize:12;font.weight:Font.Bold}
        }
    }
    Play {z:2;visible:tile.playable;panel:tile.panel;ref:tile.ref;value:tile.value;x:8;y:tile.artHeight-34}
}
