import QtQuick
import QtQuick.Controls
import "../adaptive" as A

// The only thing on a page that makes a sound.
AbstractButton {
    id:play
    required property var panel
    required property string ref
    required property var value
    readonly property bool playing:panel.audible===ref+JSON.stringify(value)
    width:30;height:30;hoverEnabled:true;activeFocusOnTab:true
    HoverHandler {cursorShape:Qt.PointingHandCursor}
    Accessible.name:(playing?"Stop ":"Play ")+(panel.fields[ref]?.label||"")+" "+panel.label(ref,value)
    contentItem:Canvas {
        readonly property bool stop:play.playing
        onStopChanged:requestPaint()
        onPaint:{
            const c=getContext("2d");c.reset();c.fillStyle="#081322"
            if(stop)c.fillRect(width/2-5,height/2-5,10,10)
            else{c.beginPath();c.moveTo(width/2-4,height/2-6);c.lineTo(width/2+7,height/2);c.lineTo(width/2-4,height/2+6);c.fill()}
        }
    }
    background:Rectangle {radius:width/2;color:play.hovered||play.activeFocus?"#fff":play.panel.glow;border.width:play.activeFocus?2:0;border.color:"#63f6f5"}
    onActiveFocusChanged:if(activeFocus)panel.show(play)
    onClicked:panel.listen(ref,value)
    Keys.onReturnPressed:click()
}
