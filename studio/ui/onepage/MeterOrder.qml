import QtQuick
import "../adaptive" as A

// Keep the order visible above the tiles that add and remove meters.
Flow {
    id:order
    required property var editor
    spacing:5
    readonly property var picked:visible&&Array.isArray(editor.now)?editor.now:[]
    function move(i,by){
        const list=picked.slice()
        list.splice(i+by,0,list.splice(i,1)[0])
        editor.panel.set(editor.ref,list)
        editor.panel.tap(editor.ref,list[i+by])
    }
    Repeater {
        model:order.picked.length
        Row {
            id:slot
            required property int index
            readonly property string label:order.editor.panel.label(order.editor.ref,order.picked[index])
            A.Chip {
                text:"‹";width:30;size:18;enabled:slot.index>0
                Accessible.name:"Move "+slot.label+" left"
                onActiveFocusChanged:if(activeFocus)order.editor.panel.show(slot)
                onClicked:order.move(slot.index,-1)
            }
            A.Label {text:slot.label;leftPadding:5;rightPadding:5;height:34;font.pixelSize:13}
            A.Chip {
                text:"›";width:30;size:18;enabled:slot.index<order.picked.length-1
                Accessible.name:"Move "+slot.label+" right"
                onActiveFocusChanged:if(activeFocus)order.editor.panel.show(slot)
                onClicked:order.move(slot.index,1)
            }
        }
    }
}
