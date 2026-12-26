import QtQuick
import QtQuick.Controls
import "../adaptive" as A

Column {
    id:picker
    required property var editor
    readonly property var panel:editor.panel
    readonly property var choices:editor.field.choices||[]
    readonly property var custom:choices.find(c=>c.value==="labels-right")
    readonly property var presets:choices.filter(c=>c!==custom)
    readonly property bool manual:editor.now===custom?.value
    readonly property bool personal:panel.layout.fold.find(rule=>rule.key===editor.ref)?.controls
        .some(key=>panel.fields[key]?.changed_from_default)??false
    readonly property bool shortPage:!panel.beside&&panel.height<580
    spacing:8
    function take(){focusPick(manual?presets.length:presets.findIndex(c=>c.value===editor.now))}
    function focusPick(i){
        const item=i>=presets.length?own:cards.itemAt(Math.max(0,i))
        item?.forceActiveFocus(Qt.TabFocusReason)
    }
    component Pick: AbstractButton {
        id:pick
        required property var choice
        required property int index
        readonly property string ref:picker.editor.ref
        readonly property var value:choice?.value
        readonly property bool kept:value===picker.editor.now
        readonly property bool custom:index===picker.presets.length
        enabled:picker.editor.ready
        hoverEnabled:true;activeFocusOnTab:kept||activeFocus
        HoverHandler {cursorShape:Qt.PointingHandCursor}
        Accessible.role:Accessible.RadioButton;Accessible.checked:kept
        Accessible.name:choice?.label||"";Accessible.description:choice?.help||""
        onHoveredChanged:picker.panel.point(ref,value,hovered)
        onActiveFocusChanged:{
            if(activeFocus)picker.panel.show(pick)
            picker.panel.tab(ref,value,activeFocus&&visualFocus)
        }
        onClicked:{picker.panel.set(ref,value);if(!hovered)picker.panel.tap(ref,value)}
        Keys.onReturnPressed:click()
        Keys.onLeftPressed:picker.focusPick(index-1)
        Keys.onRightPressed:picker.focusPick(index+1)
        Keys.onUpPressed:picker.focusPick(index-grid.columns)
        Keys.onDownPressed:picker.focusPick(index+grid.columns)
        background:Rectangle {
            radius:8;color:pick.kept?"#153747":pick.hovered?"#1e344b":"#101f33"
            border.width:pick.kept||pick.visualFocus?2:1
            border.color:pick.visualFocus?"white":pick.kept?picker.panel.glow:pick.hovered?"#749cba":"#293f57"
        }
        contentItem:Item {
            Image {
                x:6;y:6;width:pick.custom?Math.min(180,parent.width*.29):parent.width-12
                height:parent.height-(pick.custom?12:33)
                source:picker.editor.art(pick.choice);fillMode:Image.PreserveAspectFit;mipmap:true
                asynchronous:true
            }
            A.Label {
                x:pick.custom?Math.min(180,parent.width*.29)+18:6
                y:pick.custom?5:parent.height-28;height:24;width:parent.width-x-6
                horizontalAlignment:pick.custom?Text.AlignLeft:Text.AlignHCenter
                text:(pick.kept?"✓  ":"")+(pick.choice?.label||"")
                font.weight:Font.DemiBold;font.pixelSize:pick.custom?16:14
                color:pick.kept||pick.custom?picker.panel.glow:"#ecf8ff"
            }
            A.Label {
                visible:pick.custom;x:Math.min(180,parent.width*.29)+18;y:29
                height:parent.height-y-5;width:parent.width-x-8;font.pixelSize:13;color:"#bbd2e4"
                wrapMode:Text.Wrap;maximumLineCount:2
                text:picker.manual?"Choose your own order, style, colors and history."
                    :picker.personal?"Switch back to use your saved meter settings."
                    :"Choose your own meters, colors and history."
            }
        }
    }
    Grid {
        id:grid;width:parent.width;columns:width>=396?3:2;spacing:8
        Repeater {
            id:cards;model:picker.presets.length
            Pick {
                choice:picker.presets[index]
                width:Math.floor((grid.width+grid.spacing)/grid.columns-grid.spacing)
                height:picker.shortPage?74:Math.min(132,(picker.panel.height-218)/2,Math.round(width*.26)+36)
            }
        }
    }
    Pick {
        id:own;index:picker.presets.length;choice:picker.custom
        width:parent.width;height:picker.shortPage?64:72
    }
}
