import QtQuick
import QtQuick.Controls as Controls
Text {
    Accessible.role:Accessible.StaticText
    Accessible.name:text
    // Inside a control, the control says it.
    Accessible.ignored:{if(!text)return true;for(let p=parent;p;p=p.parent)if(p instanceof Controls.AbstractButton)return true;return false}
    color:"#ecf8ff"
    font.family:"Inter"
    font.pixelSize:15
    verticalAlignment:Text.AlignVCenter
    textFormat:Text.PlainText
    elide:Text.ElideRight
    minimumPixelSize:11
    fontSizeMode:Text.HorizontalFit
}
