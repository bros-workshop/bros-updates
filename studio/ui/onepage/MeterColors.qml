import QtQuick
import "../adaptive" as A

Column {
    id:grid
    required property var editor
    spacing:6
    function take(){buttons.itemAt(0)?.forceActiveFocus(Qt.TabFocusReason)}
    A.Label {
        width:parent.width;font.pixelSize:13;color:"#b8d5e5";wrapMode:Text.Wrap
        text:grid.editor.field.help||""
    }
    Grid {
        id:swatches;width:parent.width;columns:width>=730?3:2;spacing:6
        Repeater {
            id:buttons;model:grid.editor.field.entries||[]
            A.Chip {
                id:button
                required property var modelData
                readonly property string key:modelData.value
                readonly property var value:grid.editor.now?.[key]
                width:Math.floor((swatches.width+swatches.spacing)/swatches.columns-swatches.spacing)
                height:38;picked:value!==undefined
                text:modelData.label+" · "+(picked?grid.editor.panel.label("meter_colors",value):"Default")
                contentItem:Item {
                    MeterStrip {
                        id:sample;x:4;width:Math.min(58,parent.width*.22);height:12
                        anchors.verticalCenter:parent.verticalCenter
                        panel:grid.editor.panel;meter:button.key
                    }
                    A.Label {
                        x:sample.x+sample.width+8;height:parent.height;width:parent.width-x-2
                        text:button.text;font.pixelSize:13;font.weight:Font.DemiBold
                        color:button.picked?button.accent:"#d3dff1"
                    }
                }
                Accessible.description:grid.editor.field.help||""
                onHoveredChanged:grid.editor.panel.point(grid.editor.ref,key,hovered)
                onActiveFocusChanged:{
                    if(activeFocus)grid.editor.panel.show(button)
                    grid.editor.panel.tab(grid.editor.ref,key,activeFocus&&visualFocus)
                }
                onClicked:{
                    const copy=Object.assign({},grid.editor.now)
                    const values=grid.editor.field.values,at=values.indexOf(value)+1
                    if(at===values.length)delete copy[key]
                    else copy[key]=values[at]
                    grid.editor.panel.set(grid.editor.ref,copy)
                    if(!hovered)grid.editor.panel.tap(grid.editor.ref,key)
                }
            }
        }
    }
}
