import QtQuick
import QtQuick.Controls
import "../adaptive" as A

Item {
    id:control
    required property string ref
    required property var panel
    property bool shared:false
    readonly property var field:panel.fields[ref]||({})
    readonly property var now:panel.value(ref)
    readonly property var need:panel.blocker(ref)
    readonly property string error:panel.problem(ref)
    readonly property bool lit:panel.lit===ref
    readonly property bool sound:!!field.can_audition
    readonly property bool ready:!!field.key&&!field.loading
        &&!(field.inherited_choices_key&&panel.page.facts_pending&&!Array.isArray(now))
    // On and off share one switch. The stage shows the difference.
    readonly property bool pair:field.type==="toggle"||(field.choices?.length===2&&["off","on"].every(v=>field.choices.some(c=>c.value===v)))
    readonly property var yes:field.type==="toggle"?true:"on"
    readonly property var no:field.type==="toggle"?false:"off"
    readonly property bool folded:!!panel.layout.fold&&!!need
    readonly property bool resettable:panel.bar&&field.can_unset&&field.changed_from_default
    readonly property string kind:ref==="meter_layout"?"layouts"
        :["map","text","action"].includes(field.type)?field.type
        :["slider","number"].includes(field.type)?"slider":pair?"toggle":"tiles"
    visible:!!field.key&&(!folded||panel.requested===ref||!!error||need?.explain===ref)
    height:visible?body.y+body.height+(note.visible?note.height+4:0):0
    function take() {
        if(folded){why.forceActiveFocus(Qt.TabFocusReason);return}
        const target=body.item
        if(target?.take)target.take()
        else target?.forceActiveFocus(Qt.TabFocusReason)
    }
    function art(choice) {
        const p=choice?.preview||{}
        return panel.app.localUrl(p.tile||p.idle||p.image||choice?.waveform?.image)
    }

    Rectangle {
        anchors.fill:parent;anchors.margins:-7;radius:10
        color:Qt.alpha(control.panel.glow,.075);border.width:1.5;border.color:Qt.alpha(control.panel.glow,.9)
        opacity:control.lit?1:0
        Behavior on opacity {enabled:!control.panel.app.calm;NumberAnimation {duration:320}}
    }
    Item {
        id:caption;width:parent.width;height:visible?26:0
        visible:control.panel.bar?control.folded||control.kind!=="action"&&(control.kind!=="toggle"||control.resettable)
            :control.kind==="tiles"||control.kind==="slider"
        A.Label {
            id:name;height:24;text:control.field.label||"";font.weight:Font.DemiBold;font.pixelSize:15
            width:Math.min(implicitWidth,control.panel.bar?parent.width-resetButton.width-(control.kind==="slider"?104:8):parent.width*.6)
            fontSizeMode:control.panel.bar?Text.HorizontalFit:Text.FixedSize
            opacity:control.need?.72:1
        }
        A.Label {
            visible:!control.need&&control.kind==="slider"
            anchors.right:resetButton.left;anchors.rightMargin:8;height:24;font.pixelSize:15;font.weight:Font.DemiBold;color:control.panel.glow
            text:control.panel.label(control.ref,control.now)
        }
        A.Label {
            visible:control.panel.bar&&control.ref==="meters"&&!control.folded
            anchors.right:resetButton.left;anchors.rightMargin:10;height:24
            text:"Sample readings";font.pixelSize:13;color:"#b8d5e5"
        }
        A.Chip {
            id:resetButton
            anchors.right:parent.right;height:24;width:visible?66:0
            visible:control.resettable&&!control.folded
            enabled:!control.panel.sending&&!control.panel.queue.length
            text:"Reset";hint:control.field.unset_label||""
            Accessible.name:"Reset "+(control.field.label||"")
            onActiveFocusChanged:if(activeFocus)control.panel.show(caption)
            onClicked:control.panel.reset(control.ref)
        }
    }
    AbstractButton {
        id:why
        visible:!!control.need
        anchors.right:parent.right;anchors.rightMargin:!control.folded&&control.kind==="toggle"&&!control.shared?66:0
        y:control.folded?28:control.kind==="toggle"||control.kind==="action"?6:0;height:24;z:3
        width:Math.min(implicitWidth,parent.width-(caption.visible&&!control.folded?name.width+10:0));leftPadding:9;rightPadding:9
        Accessible.name:(control.need?.why||"")+". "+(control.need?.go||"Show that setting")
        contentItem:A.Label {text:(control.need?.why||"")+(control.need?.go?"  ·  "+control.need.go:"  ›");font.pixelSize:13;color:why.hovered||why.activeFocus?"#fff":"#ffcf94"}
        background:Rectangle {radius:6;color:why.hovered?"#4a3a2a":"#2b2620";border.width:why.activeFocus?2:0;border.color:"white"}
        hoverEnabled:true;activeFocusOnTab:true
        HoverHandler {cursorShape:Qt.PointingHandCursor}
        onActiveFocusChanged:if(activeFocus)control.panel.show(control)
        onClicked:{
            if(!control.need)return
            if(control.folded&&control.need.set!==undefined)control.panel.arrival=control.ref
            control.panel.fix(control.need)
        }
        Keys.onReturnPressed:click()
    }
    Loader {
        id:body;y:control.folded?56:caption.height+(caption.visible?3:0);width:parent.width
        active:!control.folded
        opacity:control.need?.42:1
        Behavior on opacity {enabled:!control.panel.app.calm;NumberAnimation {duration:160}}
        sourceComponent:({tiles:tiles,slider:slider,toggle:toggle,action:action,layouts:layouts,map:colors,text:input})[control.kind]
    }
    A.Label {
        id:note;visible:!!control.error;y:body.y+body.height+4;width:parent.width
        text:control.error;color:"#ffa3a0";font.pixelSize:13;wrapMode:Text.Wrap
        fontSizeMode:Text.FixedSize;elide:Text.ElideNone
    }

    Component {id:layouts;MeterLayouts {editor:control}}
    Component {id:colors;MeterColors {editor:control}}
    Component {
        id:input
        Item {
            id:typed
            // A one-page layout shows the field as a card beside the switches.
            readonly property bool boxed:!control.panel.bar
            height:stack.implicitHeight+(boxed?24:0)
            function take(){entry.forceActiveFocus(Qt.TabFocusReason)}
            Rectangle {
                anchors.fill:parent;visible:typed.boxed;radius:9;color:entry.activeFocus?"#14293d":"#101f33"
                border.width:1;border.color:entry.activeFocus?Qt.alpha(control.panel.glow,.65):"#22374c"
            }
            Column {
                id:stack
                x:typed.boxed?14:0;y:typed.boxed?12:0;width:parent.width-2*x;spacing:6
                A.Label {
                    visible:typed.boxed;width:parent.width;text:control.field.label||""
                    font.pixelSize:15;font.weight:Font.DemiBold
                }
                Row {
                    spacing:6;height:38;width:parent.width
                    TextField {
                        id:entry;width:parent.width-86;height:38
                        text:control.now||"";placeholderText:control.field.placeholder||""
                        color:"white";placeholderTextColor:"#99bdce";selectByMouse:true
                        background:Rectangle {radius:6;color:"#081321";border.color:entry.activeFocus?"#75ede6":"#314f65"}
                        Accessible.name:control.field.label||""
                        onActiveFocusChanged:{
                            if(activeFocus)control.panel.show(control)
                            control.panel.tab(control.ref,text,activeFocus)
                        }
                        onAccepted:if(save.enabled)save.click()
                        // Show the owner's tidy spelling once it saves ("hey computer" becomes "Hey Computer").
                        Connections {
                            target:control
                            function onNowChanged() {
                                const tidy=x=>String(x??"").toLowerCase().replace(/[^\p{L}\p{N}]+/gu,"")
                                if(!entry.activeFocus||tidy(entry.text)===tidy(control.now))entry.text=control.now||""
                            }
                        }
                    }
                    A.Chip {
                        id:save;text:"Save";width:80;height:38
                        enabled:control.ready&&entry.text!==control.now
                        onClicked:control.panel.set(control.ref,entry.text)
                    }
                }
                A.Label {
                    visible:typed.boxed&&!!control.field.help;width:parent.width
                    text:visible?control.field.help:"";font.pixelSize:13;color:"#a9c6d6";wrapMode:Text.Wrap
                }
            }
        }
    }
    Component {
        id:tiles
        Column {
            spacing:6
            function take(){grid.take()}
            MeterOrder {width:parent.width;editor:control;visible:control.field.type==="order"}
            Grid {
                width:parent.width
                id:grid
                readonly property bool multiple:["multi","order"].includes(control.field.type)
                readonly property var selected:multiple&&Array.isArray(control.now)?control.now:[]
                readonly property var choices:control.field.type==="toggle"&&!control.field.choices?.length?[{value:false,label:"Off"},{value:true,label:"On"}]:control.field.choices||[]
                readonly property int count:choices.length
                // Compare as many as possible at once without shrinking a picture below a useful size.
                readonly property int least:count>6?92:118
                readonly property int fits:Math.max(2,Math.floor((width+spacing)/(least+spacing)))
                columns:count<=fits?count:count>6?Math.min(fits,Math.ceil(count/2)):fits>=count?count:Math.min(fits,2)
                spacing:8
                property alias items:items
                function take(){(items.itemAt(Math.max(0,choices.findIndex(c=>c.value===control.now)))||items.itemAt(0))?.forceActiveFocus(Qt.TabFocusReason)}
                function go(at){items.itemAt(Math.max(0,Math.min(count-1,at)))?.forceActiveFocus(Qt.TabFocusReason)}
                Repeater {
                    id:items
                    model:grid.count
                    Tile {
                        required property int index
                        readonly property var choice:grid.choices[index]||({})
                        width:Math.floor((grid.width+grid.spacing)/grid.columns-grid.spacing)
                        artHeight:control.panel.bar&&control.ref==="panels"?68
                            :control.ref==="meters"?(control.panel.beside?64:45)
                            :Math.min(grid.count>6?78:96,width*(grid.count>6?.78:.58))
                        panel:control.panel;ref:control.ref;value:choice.value
                        text:String(choice.label??choice.value??"");help:choice.help||control.field.help||""
                        note:control.field.explain?choice.help||"":""
                        recommended:control.panel.bar&&!!choice.pick
                        picture:control.art(choice)
                        multiple:grid.multiple
                        kept:multiple?grid.selected.includes(choice.value):choice.value===control.now
                        playable:control.sound&&!["off",false].includes(choice.value)
                        enabled:control.ready&&!choice.disabled
                        onStep:by=>grid.go(index+(Math.abs(by)>1?Math.sign(by)*grid.columns:by))
                    }
                }
            }
        }
    }
    Component {
        id:slider
        Item {
            id:range
            height:(marks.visible?58:38)+(explain.visible?explain.implicitHeight:0)
            A.Label {
                id:explain;visible:control.ref==="chill_factor";y:38;width:parent.width
                text:visible?control.field.help||"":""
                font.pixelSize:13;color:"#b8d5e5";wrapMode:Text.Wrap
            }
            readonly property real low:Number(control.field.min??0)
            readonly property real high:Number(control.field.max??100)
            readonly property var names:Object.entries(control.field.value_aliases||{}).map(([name,v])=>({name:name.charAt(0).toUpperCase()+name.slice(1),v:Number(v)}))
            function take(){bar.forceActiveFocus(Qt.TabFocusReason)}
            Slider {
                id:bar
                width:parent.width;height:38;from:range.low;to:range.high;stepSize:control.field.step||1
                snapMode:Slider.SnapAlways;enabled:control.ready;hoverEnabled:true;activeFocusOnTab:true
                Accessible.name:control.field.label||"";Accessible.description:control.panel.label(control.ref,value)
                readonly property real shown:Number(control.now??range.low)
                onShownChanged:if(!pressed)value=shown
                Component.onCompleted:value=shown
                onMoved:{
                    if(pressed)control.panel.sliding=control.ref
                    control.panel.drag(control.ref,Math.round(value*1000)/1000)
                    if(!pressed)commit.restart()
                }
                onPressedChanged:if(!pressed){commit.stop();finish()}
                // Holding an arrow key saves once, when it stops.
                Timer {id:commit;interval:380;onTriggered:bar.finish()}
                function finish(){
                    control.panel.sliding=""
                    const v=Math.round(value*1000)/1000
                    if(control.panel.drafts[control.ref]!==undefined)control.panel.set(control.ref,v)
                    if(!hovered)control.panel.tap(control.ref,v)
                }
                HoverHandler {onHoveredChanged:control.panel.point(control.ref,null,hovered)}
                onActiveFocusChanged:{
                    if(activeFocus)control.panel.show(control)
                    control.panel.tab(control.ref,null,activeFocus&&visualFocus)
                }
                WheelHandler {acceptedModifiers:Qt.ControlModifier;onWheel:event=>{if(event.angleDelta.y>0)bar.increase();else bar.decrease();bar.moved()}}
                background:Item {
                    x:bar.leftPadding;y:bar.height/2-3;width:bar.availableWidth;height:6
                    Rectangle {anchors.fill:parent;radius:3;color:"#1a2c41";border.color:"#2f4960"}
                    Rectangle {
                        width:bar.handle.x-bar.leftPadding+bar.handle.width/2;height:6;radius:3
                        gradient:Gradient {orientation:Gradient.Horizontal;GradientStop {position:0;color:"#3fb9e9"} GradientStop {position:1;color:control.panel.glow}}
                    }
                }
                handle:Rectangle {
                    x:bar.leftPadding+bar.visualPosition*(bar.availableWidth-width);y:(bar.height-height)/2
                    width:24;height:24;radius:12;color:bar.pressed?"#fff":"#f5fbff"
                    border.width:bar.activeFocus||bar.hovered?4:3;border.color:bar.visualFocus?"#63f6f5":control.panel.glow
                }
            }
            Item {
                id:marks;visible:range.names.length>0;y:36;x:12;width:parent.width-24;height:22
                Repeater {
                    model:range.names.length
                    AbstractButton {
                        id:mark
                        required property int index
                        readonly property var at:range.names[index]
                        x:Math.max(-12,Math.min(parent.width-width+12,parent.width*(at.v-range.low)/(range.high-range.low)-width/2))
                        width:contentItem.implicitWidth+12;height:22;hoverEnabled:true;activeFocusOnTab:false
                        HoverHandler {cursorShape:Qt.PointingHandCursor}
                        Accessible.name:at.name
                        contentItem:A.Label {text:mark.at.name;font.pixelSize:13;horizontalAlignment:Text.AlignHCenter;color:mark.hovered||control.now===mark.at.v?"#ecf8ff":"#9dbccd"}
                        background:null
                        onClicked:control.panel.set(control.ref,mark.at.v)
                    }
                }
            }
        }
    }
    Component {
        id:toggle
        Card {
            panel:control.panel;ref:control.ref;yes:control.yes;no:control.no
            stacked:control.shared
            on:control.now===control.yes
            text:control.field.label||"";help:control.field.help||""
            picture:control.art((control.field.choices||[]).find(c=>c.value===control.yes))||control.art(control.field)
            playable:control.sound
            enabled:control.ready
        }
    }
    Component {
        id:action
        // Dressed as his tiles are, with a picture of what it does.
        A.Chip {
            id:deed
            readonly property string picture:control.art(control.field)
            height:picture?58:44;width:parent?.width??0;size:14
            text:control.field.button||control.field.label||""
            background:Rectangle {
                radius:9;color:deed.down?"#18334a":deed.hovered?"#1a2e45":"#101f33"
                border.width:deed.ringed?2:1;border.color:deed.ringed?"white":deed.hovered?"#6b92a8":"#22374c"
            }
            contentItem:Item {
                Item {
                    // Up close, where the setting's `look` says.
                    id:shown
                    readonly property var look:control.field.look||[.5,.5,1]
                    height:parent.height;width:deed.picture?Math.round(height*1.35):0;clip:true
                    Image {
                        height:parent.height*parent.look[2];width:height*implicitWidth/Math.max(1,implicitHeight)
                        x:parent.width/2-width*parent.look[0];y:parent.height/2-height*parent.look[1]
                        source:deed.picture;mipmap:true;asynchronous:true
                    }
                }
                A.Label {
                    x:shown.width?shown.width+8:0;width:parent.width-x;height:parent.height
                    text:deed.text;font.pixelSize:deed.size;font.weight:Font.DemiBold
                    horizontalAlignment:shown.width?Text.AlignLeft:Text.AlignHCenter
                    color:deed.hovered||deed.activeFocus?"#fff":"#d3dff1"
                }
            }
            enabled:control.ready&&!control.panel.sending
            onHoveredChanged:control.panel.point(control.ref,null,hovered)
            onActiveFocusChanged:{
                if(activeFocus)control.panel.show(control)
                control.panel.tab(control.ref,null,activeFocus&&visualFocus)
            }
            onClicked:{control.panel.tap(control.ref,null);control.panel.act(control.ref)}
        }
    }
}
