import QtQuick
import QtQuick.Controls
import "../adaptive" as A

// An on or off setting with its picture and a switch.
AbstractButton {
    id:card
    required property var panel
    required property string ref
    required property var yes
    required property var no
    // Pointing shows it on. After a press, the stage shows what was picked.
    property bool acted:false
    readonly property var demo:acted&&!on?no:yes
    property bool on:false
    property bool stacked:false
    property bool playable:false
    property string picture:""
    property string help:""
    readonly property bool shortBar: panel.bar && ["pause_fullscreen","replace_panels","peace"].includes(ref)
    readonly property string caption: panel.fields[ref]?.card_help || ""
    readonly property bool shortNote: !!caption && !panel.beside && panel.height < 550
    height: stacked ? 112 : shortBar ? (help ? 64 : 54) : shortNote ? 46 : caption ? Math.max(74,note.implicitHeight+44) : 74
    hoverEnabled:true;activeFocusOnTab:true
    HoverHandler {cursorShape:Qt.PointingHandCursor}
    Accessible.role:Accessible.CheckBox;Accessible.name:text;Accessible.description:help;Accessible.checked:on
    onHoveredChanged:{panel.point(ref,demo,hovered);if(!hovered&&!activeFocus)acted=false}
    onDemoChanged:if(hovered)panel.point(ref,demo,true);else if(panel.tabbed?.ref===ref)panel.tab(ref,demo,true)
    onActiveFocusChanged:{
        if(activeFocus)panel.show(card)
        panel.tab(ref,demo,activeFocus&&visualFocus)
        if(!activeFocus)acted=false
    }
    function take(){forceActiveFocus(Qt.TabFocusReason)}
    onClicked:{const v=on?no:yes;acted=true;panel.set(ref,v);if(!hovered)panel.tap(ref,v)}
    Keys.onReturnPressed:click()
    background:Rectangle {
        radius:9;color:card.hovered?"#1a2e45":card.on?"#14293d":"#101f33"
        border.width:card.visualFocus?2:1;border.color:card.visualFocus?"white":card.on?Qt.alpha(card.panel.glow,.65):"#22374c"
    }
    contentItem:Item {
        Rectangle {anchors.fill:art;visible:art.visible;radius:6;color:"#17162b"}
        Image {
            id:art;x:4;y:4;visible:!!card.picture&&!card.caption
            width:card.stacked?parent.width-8:116;height:card.stacked?66:parent.height-8
            source:card.caption?"":card.picture;sourceSize.width:420;fillMode:Image.PreserveAspectFit
            asynchronous:true;mipmap:true;opacity:card.on?1:.45
        }
        A.Label {
            id:name
            x:card.stacked?10:art.visible?132:14;y:card.stacked?74:card.help?(card.shortBar||card.shortNote?3:12):0
            width:toggle.x-x-8;height:card.stacked?30:card.help?23:parent.height
            text:card.text;font.pixelSize:15;font.weight:Font.DemiBold
        }
        A.Label {
            id:note;visible:!card.stacked&&!!card.help;x:name.x;y:name.y+name.height;width:toggle.x-x-10;height:parent.height-y-5
            text:card.shortNote?card.caption:card.help;font.pixelSize:13;color:"#a9c6d6";wrapMode:Text.Wrap
            maximumLineCount:card.shortNote?1:card.caption?6:2
            verticalAlignment:Text.AlignTop;fontSizeMode:Text.FixedSize
        }
        Rectangle {
            id:toggle;width:42;height:24;radius:12
            x:parent.width-width-12;y:card.stacked?77:(parent.height-height)/2
            color:card.on?card.panel.glow:"#1f3348";border.color:card.on?card.panel.glow:"#4c687c"
            Rectangle {
                width:18;height:18;radius:9;y:3;x:card.on?21:3;color:card.on?"#081322":"#b9cedb"
                Behavior on x {enabled:!card.panel.app.calm;NumberAnimation {duration:130;easing.type:Easing.OutCubic}}
            }
        }
    }
    Play {visible:card.playable;panel:card.panel;ref:card.ref;value:card.yes;x:card.stacked?10:84;y:card.stacked?36:card.height-36}
}
