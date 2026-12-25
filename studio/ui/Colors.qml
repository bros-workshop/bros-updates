import QtQuick
import "adaptive" as A

// Picking colors while the real windows, or the owner's drawing of them, wear them. One color, or a short list of them in a row.
// A list that is blank shows the colors that stand in for it, so a person changes one of those instead of starting over.
Item {
    id: picker
    required property var editor
    readonly property var opt: editor.opt
    readonly property bool compact: editor.compact
    // Colors that each have a name, and only some of them a person's own.
    readonly property var names: opt.color_names || null
    readonly property var mine: editor.candidate || ({})
    readonly property bool list: opt.format === "color-list" || !!names
    readonly property bool clear: names ? false : list ? opt.color_alpha !== false : opt.format === "color-alpha"
    readonly property var own: { editor.app.revision; editor.app.moves; return names ? [] : [].concat((editor.fits ? opt.current : editor.candidate) ?? []).filter(c => /^#([\da-f]{6}|[\da-f]{8})$/i.test(c)) }
    readonly property var held: names ? names.map(n => mine[n] || editor.stands?.[n] || "#ffffff") : own.length ? own : editor.stands || (list ? [] : ["#ffffff"])
    readonly property int most: opt.max_items ?? 10
    readonly property int least: opt.min_items ?? 1
    property int at: 0
    readonly property string now: held[Math.min(at, held.length - 1)] || "#ffffff"
    // Hue, strength, brightness and how solid. A gray has no hue of its own, so the hue stays where the hand left it.
    property real hue: 0
    property real strength: 1
    property real bright: 1
    property real solid: 1
    readonly property color pure: Qt.hsva(hue, 1, 1, 1)
    readonly property color shade: Qt.hsva(hue, strength, bright, 1)

    function hex(part) { return Math.round(part * 255).toString(16).padStart(2, "0") }
    function qml(text) { return "#" + text.slice(7) + text.slice(1, 7) }
    function spell() { return "#" + hex(shade.r) + hex(shade.g) + hex(shade.b) + (clear && solid < 1 || now.length === 9 && clear ? hex(solid) : "") }
    function read() {
        if (now.toLowerCase() === spell()) return
        const c = Qt.color(qml(now))
        if (c.hsvHue >= 0) hue = c.hsvHue
        strength = c.hsvSaturation; bright = c.hsvValue; solid = c.a
    }
    function put(text) {
        if (names) return editor.change(Object.assign({}, mine, {[names[at]]: text}))
        if (!list) return editor.change(text)
        const all = held.slice()
        all[Math.min(at, all.length)] = text
        editor.change(all)
    }
    function add() {
        const all = held.concat([held.length ? spell() : "#38d9de"])
        editor.change(all); at = all.length - 1
    }
    function drop() {
        const all = held.slice(), gone = Math.min(at, all.length - 1)
        all.splice(gone, 1); at = Math.max(0, gone - 1); editor.change(all)
    }
    onNowChanged: read()
    onOptChanged: { at = 0; read() }
    Component.onCompleted: read()

    // A place to drag in. `drag` hears where the hand is, from 0 to 1 each way.
    component Pad: Item {
        id: pad
        property real x1: 0
        property real y1: 0
        property color ink: "white"
        property bool flat: false
        property string says: ""
        signal drag(real x, real y)
        activeFocusOnTab: true
        Accessible.role: Accessible.Slider
        Accessible.name: says
        enabled: !picker.editor.blocked
        function part(v, size) { return Math.max(0, Math.min(1, v / Math.max(1, size))) }
        Keys.onPressed: e => {
            const by = {[Qt.Key_Left]: [-1, 0], [Qt.Key_Right]: [1, 0], [Qt.Key_Up]: [0, -1], [Qt.Key_Down]: [0, 1]}[e.key]
            if (!by || flat && by[1]) return
            drag(part(x1 + by[0] * .02, 1), part(y1 + by[1] * .02, 1)); e.accepted = true
        }
        MouseArea {
            anchors.fill: parent; preventStealing: true; cursorShape: Qt.CrossCursor
            function go(e) { pad.drag(pad.part(e.x, width), pad.part(e.y, height)) }
            onPressed: e => { pad.forceActiveFocus(Qt.MouseFocusReason); go(e) }
            onPositionChanged: e => go(e)
        }
        Rectangle {
            z: 2; width: 18; height: 18; radius: 9; color: pad.ink; border.width: 2; border.color: "white"
            x: pad.x1 * pad.width - 9; y: (pad.flat ? .5 : pad.y1) * pad.height - 9
            Rectangle { anchors.fill: parent; anchors.margins: -1; radius: 10; color: "transparent"; border.color: "#90000000" }
        }
        Rectangle { z: 1; visible: pad.activeFocus; anchors.fill: parent; anchors.margins: -3; radius: 9; color: "transparent"; border.color: "#9fdfe6" }
    }

    Flow {
        id: row; width: parent.width; spacing: 6; visible: picker.list
        Repeater {
            model: picker.list ? picker.held.length : 0
            A.Chip {
                required property int index
                readonly property string held: picker.held[index] || "#ffffff"
                width: 37; height: 34; picked: index === Math.min(picker.at, picker.held.length - 1); accent: "white"
                Accessible.name: (picker.names ? picker.names[index] : "Color " + (index + 1)) + ", " + held
                hint: picker.names ? picker.editor.sentence(picker.names[index]).replace(".", "") : ""
                contentItem: Rectangle { radius: 4; color: picker.qml(parent.held); border.color: "#30ffffff" }
                onClicked: picker.at = index
            }
        }
        A.Chip { width: 37; text: "+"; size: 17; Accessible.name: "Add a color"; visible: !picker.names && picker.held.length < picker.most; enabled: !picker.editor.blocked; onClicked: picker.add() }
        A.Chip { width: 37; text: "−"; size: 17; Accessible.name: "Remove this color"; visible: !picker.names && picker.held.length > picker.least; enabled: !picker.editor.blocked; onClicked: picker.drop() }
    }
    Pad {
        id: field
        y: row.visible ? row.height + 10 : 0
        width: picker.compact ? Math.floor(parent.width * .5) : parent.width
        height: picker.compact ? Math.max(60, parent.height - y - 4) : Math.min(170, Math.max(80, parent.height - y - 110))
        x1: picker.strength; y1: 1 - picker.bright; ink: picker.shade; says: "Strength and brightness"
        onDrag: (x, y) => { picker.strength = x; picker.bright = 1 - y; picker.put(picker.spell()) }
        Rectangle { anchors.fill: parent; radius: 6; color: picker.pure }
        Rectangle { anchors.fill: parent; radius: 6; gradient: Gradient { orientation: Gradient.Horizontal; GradientStop { position: 0; color: "white" } GradientStop { position: 1; color: "#00ffffff" } } }
        Rectangle { anchors.fill: parent; radius: 6; gradient: Gradient { GradientStop { position: 0; color: "#00000000" } GradientStop { position: 1; color: "black" } } }
    }
    Column {
        x: picker.compact ? field.width + 16 : 0
        y: picker.compact ? field.y : field.y + field.height + 14
        width: parent.width - x; spacing: 12
        Pad {
            width: parent.width; height: 16; flat: true; x1: picker.hue; ink: picker.pure; says: "Color"
            onDrag: x => {
                picker.hue = Math.min(.9999, x)
                // A gray or a black shows no hue at all, so it gets some.
                if (picker.strength < .05) picker.strength = 1
                if (picker.bright < .05) picker.bright = 1
                picker.put(picker.spell())
            }
            Rectangle {
                anchors.fill: parent; radius: 8
                gradient: Gradient {
                    orientation: Gradient.Horizontal
                    GradientStop { position: 0; color: "#ff0000" } GradientStop { position: 1 / 6; color: "#ffff00" }
                    GradientStop { position: 2 / 6; color: "#00ff00" } GradientStop { position: 3 / 6; color: "#00ffff" }
                    GradientStop { position: 4 / 6; color: "#0000ff" } GradientStop { position: 5 / 6; color: "#ff00ff" }
                    GradientStop { position: 1; color: "#ff0000" }
                }
            }
        }
        Pad {
            visible: picker.clear; width: parent.width; height: 16; flat: true; x1: picker.solid; ink: Qt.alpha(picker.shade, picker.solid); says: "How solid"
            onDrag: x => { picker.solid = x; picker.put(picker.spell()) }
            Rectangle {
                anchors.fill: parent; radius: 8; border.color: "#40ffffff"
                gradient: Gradient { orientation: Gradient.Horizontal; GradientStop { position: 0; color: Qt.alpha(picker.shade, 0) } GradientStop { position: 1; color: picker.shade } }
            }
        }
        Row {
            spacing: 8
            Rectangle {
                width: 116; height: 34; radius: 6; color: "#0d1929"; border.color: typed.activeFocus ? "#9fdfe6" : "#344960"
                TextInput {
                    id: typed
                    anchors.fill: parent; anchors.leftMargin: 10; verticalAlignment: TextInput.AlignVCenter; clip: true
                    font.family: "JetBrainsMono Nerd Font"; font.pixelSize: 14; color: "#e2eef8"; selectByMouse: true; activeFocusOnTab: true
                    enabled: !picker.editor.blocked; maximumLength: 9; Accessible.name: "Color code"
                    readonly property string is: picker.now
                    onIsChanged: if (!activeFocus) text = is
                    onActiveFocusChanged: if (!activeFocus) text = is
                    Component.onCompleted: text = is
                    onTextEdited: {
                        const code = (text[0] === "#" ? "" : "#") + text
                        if (/^#[\da-f]{6}$/i.test(code) || picker.clear && /^#[\da-f]{8}$/i.test(code)) picker.put(code.toLowerCase())
                    }
                }
            }
            A.Chip {
                readonly property string name: picker.names?.[picker.at] || ""
                visible: !!name || !!picker.opt.blank; text: name ? "The Deck’s " + name : picker.opt.blank || ""; enabled: !picker.editor.blocked
                picked: name ? !picker.mine[name] : !picker.own.length
                onClicked: {
                    if (name) { const rest = Object.assign({}, picker.mine); delete rest[name]; return picker.editor.change(rest) }
                    picker.at = 0; picker.editor.change(null)
                }
            }
        }
        A.Label {
            visible: !picker.compact && !!picker.opt.help; width: parent.width; topPadding: 4
            text: picker.editor.sentence(picker.opt.help); color: "#b4cddd"; font.pixelSize: 14; wrapMode: Text.Wrap; fontSizeMode: Text.FixedSize
        }
    }
}
