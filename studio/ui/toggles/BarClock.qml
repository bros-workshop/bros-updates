import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Quickshell
import Quickshell.Io
import "clockface.js" as Face

// What the clock on the bar says. Somebody types an example, "12 WED DEC 26 12:34 PM", and sees it at once with today
// in it. A part that could mean something else can be clicked. core/lib/clock_form.py does the reading.
ColumnLayout {
    id: say
    required property Item page
    readonly property alias field: field
    readonly property var bar: page.saved.bar && page.saved.bar.form ? page.saved.bar : ({form:"", own:false, lines:[], ready:[], rooms:[]})
    readonly property bool typed: field.typed
    property var picks: ({})
    property var read: null
    property string asked: ""
    readonly property string problem: typed && read && read.error ? read.error : ""
    readonly property var lines: typed && read && read.lines ? read.lines : bar.lines
    readonly property bool stacked: bar.style === "two-lines"
    // A dot for PM, as the bar draws it (topshelf/plugin/lib/clockface.luau): only when it counts 12 hours.
    readonly property bool dotted: stacked && !!bar.dot && (lines[0] || []).some(p => /I$/.test(p.token))
    readonly property bool afternoon: page.now.getUTCHours() >= 12
    // A screen too narrow for all of it, and what it shows instead.
    readonly property var less: (typed && read ? read.less : bar.less) || []
    function write(parts) { return parts.map(p => Face.write(p.token,page.now)).join("") }
    function ask() {
        const words = field.text.trim()
        if (!typed || !words) { read = null; return }
        if (reader.running) { again = true; return }
        again = false
        reader.command = ["python3","-ISB",Quickshell.env("HYPRBRO_ROOT")+"/core/lib/clock_form.py",words,JSON.stringify(picks),bar.form,bar.style || "",JSON.stringify(bar.rooms || [])]
        reader.running = true
    }
    property bool again: false
    function put(form) { page.change("bar",form) }
    function use() { if (typed && read && read.form) put(read.form) }
    function pick(part, choice) {
        // What a part is, and whether it has a leading zero, are picked one by one.
        const next = Object.assign({},picks), zero = c => c === "zero" || c === "bare"
        next[part.at] = (next[part.at] || []).filter(c => zero(c) !== zero(choice)).concat([choice])
        picks = next
        if (typed) ask()
    }
    function settled() { field.typed = false; picks = ({}); read = null }
    spacing: page.slim ? 7 : 9

    Process {
        id: reader
        stdout: StdioCollector {id:out}
        onExited: {
            try { say.read = JSON.parse(out.text) } catch (e) {}
            if (say.again) say.ask()
        }
    }
    RowLayout {
        spacing: 12
        Text {text:"On the bar"; color:"#eaf5ff"; font.family:"Inter"; font.pixelSize:16; font.bold:true; Layout.fillWidth:true; Accessible.role:Accessible.Heading; Accessible.name:text}
        ControlButton {
            visible:say.bar.own; text:"Back to the Deck’s own"; accent:"#e5adff"; implicitHeight:32; enabled:say.page.ready
            onClicked:say.put("deck")
        }
        ControlButton {
            text:"Style, place and size  ›"; accent:"#e5adff"; implicitHeight:32
            onClicked:say.page.studioRequested("topshelf","clock_style")
        }
    }
    RowLayout {
        spacing: 6
        visible:typeof say.bar.twelve === "boolean"      // a clock without the hour counts neither
        Repeater {
            model:[["12-hour",true],["24-hour",false]]
            delegate: ControlButton {
                required property var modelData
                text:modelData[0]; Layout.preferredWidth:112; implicitHeight:36; accent:"#ffcd78"; enabled:say.page.ready
                checked:say.bar.twelve === modelData[1]; emphasized:checked
                Accessible.name:modelData[0]+" clock on the bar"; Accessible.role:Accessible.RadioButton
                onClicked:if (!checked) say.put(modelData[0].replace("-"," "))
            }
        }
        Item {Layout.fillWidth:true}
    }
    Glass {
        id: strip
        Layout.fillWidth:true; Layout.preferredHeight:62; accent:"#ffcd78"; lit:say.typed && !say.problem
        Text {
            anchors.fill:parent; anchors.margins:14; visible:!!say.problem; text:say.problem; Accessible.role:Accessible.StaticText; Accessible.name:text; onTextChanged:if (text) Accessible.announce(text); color:"#ffca8e"
            font.family:"Inter"; font.pixelSize:14; wrapMode:Text.WordWrap; verticalAlignment:Text.AlignVCenter; horizontalAlignment:Text.AlignHCenter
        }
        // One part of the clock, in the bar's letters. A click offers what else it could be.
        component Part: AbstractButton {
            id: part
            required property var modelData
            property real size: 21
            property bool heavy: false
            property bool small: false      // the date under the time
            readonly property bool open: modelData.options.length > 0
            enabled:open; hoverEnabled:open; focusPolicy:open ? Qt.TabFocus : Qt.NoFocus
            HoverHandler {cursorShape:Qt.PointingHandCursor}
            Accessible.name:open ? modelData.part+", "+contentItem.text : contentItem.text
            contentItem: Text {
                text:Face.write(part.modelData.token,say.page.now); textFormat:Text.PlainText; Accessible.ignored:true
                color:part.hovered || part.visualFocus || menu.of === part ? "#ffe2ad" : "#f3f8ff"
                font.family:say.bar.font || "Inter"; font.pixelSize:part.size; font.weight:part.heavy ? Font.Bold : part.small ? Font.DemiBold : say.bar.weight || Font.Normal
                font.letterSpacing:part.small && text === text.toUpperCase() ? .7 : 0
                font.features:({tnum:1})
            }
            background: Item {
                Rectangle {
                    visible:part.open && say.typed; width:parent.width; height:part.hovered || part.visualFocus ? 2 : 1; y:parent.height+(part.heavy ? -3 : part.small ? -1 : 1)
                    color:"#ffcd78"; opacity:part.hovered || part.visualFocus ? 1 : .5
                }
            }
            onClicked: menu.show(part)
            Keys.onReturnPressed: click()
        }
        Row {
            id: one
            visible:!say.stacked && !say.problem; anchors.centerIn:parent
            scale:Math.min(1,(strip.width-28)/Math.max(1,width))
            Repeater {model:say.stacked ? [] : say.lines[0] || []; delegate:Part {}}
        }
        Column {
            visible:say.stacked && !say.problem; anchors.centerIn:parent; spacing:-2
            scale:Math.min(1,(strip.width-28)/Math.max(1,width))
            Row {
                id: time
                readonly property real size: say.lines[2]?.length ? 24 : 30
                readonly property real mark: size*.727/(say.lines[2]?.length ? .6 : .8)
                readonly property real place: mark*.22      // the dot and its gap, held on both sides all day
                anchors.horizontalCenter:parent.horizontalCenter; spacing:say.dotted ? 0 : 3
                anchors.horizontalCenterOffset:say.dotted && say.afternoon ? -place/4 : 0
                Item {visible:say.dotted; width:time.place; height:1}
                Row {Repeater {id:digits; model:say.stacked ? say.lines[0] || [] : []; delegate:Part {size:time.size; heavy:true}}}
                Item {
                    visible:say.dotted; width:time.place; height:parent.height
                    Accessible.role:Accessible.StaticText; Accessible.name:say.write(say.lines[1] || [])
                    Rectangle {
                        visible:say.afternoon; width:time.mark*.15; height:width; radius:width/2; color:say.bar.dot || "white"
                        anchors.right:parent.right; y:(digits.count ? digits.itemAt(0)?.baselineOffset ?? 0 : 0)-time.size*.727
                    }
                }
                Row {Repeater {model:say.stacked && !say.dotted ? say.lines[1] || [] : []; delegate:Part {size:11; heavy:true}}}
            }
            Row {
                anchors.horizontalCenter:parent.horizontalCenter
                Repeater {model:say.stacked ? say.lines[2] || [] : []; delegate:Part {size:say.lines[0]?.length ? 12 : 21; small:true}}
            }
        }
    }
    Repeater {
        model:say.less
        delegate: Text {
            required property var modelData
            text:(/^(eDP|LVDS|DSI)/.test(modelData[0]) ? "On the laptop’s screen:  " : modelData[0] ? "On "+modelData[0]+":  " : "The bar has room for:  ")
                + modelData[1].map(t => Face.write(t,say.page.now)).join("")
            color:"#c5d6e9"; font.family:"Inter"; font.pixelSize:13; Layout.fillWidth:true; horizontalAlignment:Text.AlignHCenter; elide:Text.ElideRight; Accessible.role:Accessible.StaticText; Accessible.name:text
        }
    }
    Popup {
        id: menu
        property Item of: null
        readonly property var part: of ? of.modelData : null
        function show(target) {
            of = target
            const at = target.mapToItem(say,target.width/2,target.height)
            x = Math.max(0,Math.min(say.width-width,at.x-width/2)); y = at.y+8
            open()
        }
        onClosed: of = null
        padding:8; width:196
        background: Glass {accent:"#ffcd78"; solid:"#131f33"}
        contentItem: Column {
            spacing:2
            Repeater {
                model:menu.part ? menu.part.options : []
                delegate: AbstractButton {
                    id: choice
                    required property var modelData
                    width:180; height:32; hoverEnabled:true; focusPolicy:Qt.StrongFocus; checked:modelData.on
                    HoverHandler {cursorShape:Qt.PointingHandCursor}
                    Accessible.name:modelData.label
                    Accessible.role:Accessible.RadioButton; Accessible.checkable:true; Accessible.checked:checked
                    onClicked: { say.pick(menu.part,modelData.pick); menu.close() }
                    Keys.onReturnPressed: click()
                    background: Rectangle {radius:6; color:choice.checked ? "#28ffcd78" : choice.hovered || choice.visualFocus ? "#253a57" : "transparent"}
                    contentItem: RowLayout {
                        Text {Layout.leftMargin:4; Layout.fillWidth:true; text:choice.modelData.label; color:choice.checked ? "#ffcd78" : "#eaf5ff"; font.family:"Inter"; font.pixelSize:13}
                        Text {Layout.rightMargin:4; text:Face.write(choice.modelData.token,say.page.now); color:"#c5d6e9"; font.family:say.bar.font || "Inter"; font.pixelSize:13}
                    }
                }
            }
        }
    }
    RowLayout {
        spacing: 9
        TextField {
            id: field
            property bool typed: false
            Layout.fillWidth:true; Layout.preferredHeight:40; leftPadding:12; rightPadding:12; maximumLength:80; selectByMouse:true
            enabled:!!say.bar.form; readOnly:say.page.busy
            color:"#f1f6ff"; font.family:"Inter"; font.pixelSize:15; Accessible.name:"The clock on the bar, the way you want it"
            background: Glass {focused:field.activeFocus}
            Binding {target:field; property:"text"; value:say.bar.lines.map(l => say.write(l)).filter(Boolean).join(" "); when:!field.typed}
            onTextEdited: { typed = true; say.picks = ({}); say.ask() }
            onActiveFocusChanged: if (activeFocus && !typed) selectAll()
            onAccepted: say.use()
            Keys.onShortcutOverride: event => event.accepted = event.key === Qt.Key_Escape && typed
            Keys.onEscapePressed: { say.settled(); selectAll() }
        }
        ControlButton {
            text:"Put it on the bar"; emphasized:enabled; enabled:say.page.ready && say.typed && !!say.read && !!say.read.form
            onClicked:say.use()
        }
    }
    Flow {
        Layout.fillWidth:true; spacing:6
        Repeater {
            model:say.bar.ready
            delegate: ControlButton {
                required property var modelData
                text:modelData.line.map(t => Face.write(t,say.page.now)).join(""); implicitHeight:32; enabled:say.page.ready; checked:!say.typed && modelData.form === say.bar.form
                Accessible.name:"Show the clock as "+text
                onClicked:say.put(modelData.form)
            }
        }
    }
}
