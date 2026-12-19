import QtQuick
import "../adaptive" as A

Column {
    id:group
    required property var panel_
    required property var spec
    spacing:10
    function find(ref) {
        for(let r=0;r<rows.count;r++){
            const cells=rows.itemAt(r)?.cells
            for(let c=0;c<(cells?.count||0);c++)if(cells.itemAt(c)?.ref===ref)return cells.itemAt(c)
        }
        return null
    }
    Item {
        width:parent.width;height:25
        A.Label {id:name;height:parent.height;text:group.spec.title;font.pixelSize:17;font.weight:Font.Bold;color:"#f4fbff"}
        Rectangle {
            x:name.implicitWidth+14;y:13;height:1;width:parent.width-x
            gradient:Gradient {orientation:Gradient.Horizontal
                GradientStop {position:0;color:Qt.alpha(group.panel_.glow,.55)} GradientStop {position:1;color:Qt.alpha(group.panel_.glow,0)}}
        }
    }
    Repeater {
        id:rows
        model:group.spec.controls.length
        // A nested list puts short controls side by side.
        Flow {
            id:line
            required property int index
            readonly property var keys:[].concat(group.spec.controls[index])
            readonly property int across:width>=keys.length*(shortRow?112:150)?keys.length:1
            readonly property bool shortRow:keys.every(k=>group.panel_.fields[k]?.type==="action")
            property alias cells:cells
            width:group.width;spacing:8
            Repeater {
                id:cells
                model:line.keys.length
                Control {
                    required property int index
                    ref:line.keys[index];panel:group.panel_
                    shared:line.across>1
                    width:Math.floor((line.width+line.spacing)/line.across-line.spacing)
                }
            }
        }
    }
}
