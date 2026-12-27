import QtQuick
import QtQuick.Controls
import Quickshell
import Quickshell.Io
import "."

FocusScope {
    id: page
    required property var ui
    property string launchPage: ""
    objectName: "displays"
    readonly property int extra: ui.extra
    readonly property bool stacked: width < 798 + extra*24
    readonly property int gap: ui.gap
    property var state: null
    property var screens: []
    property string port: ""
    property string pending: ""
    property string notice: ""
    property bool launched: false
    property int seconds: 0
    readonly property bool busy: !!pending || !!tvWindow
    readonly property bool trial: state?.seconds > 0
    readonly property bool dirty: !!state && JSON.stringify(screens) !== JSON.stringify(state.screens)
    readonly property var selected: screens.find(s => s.port === port)
    readonly property var laptop: screens.find(s => s.internal)
    readonly property var active: screens.filter(s => !s.off)
    readonly property var modes: selected?.modes || []
    readonly property var mode: modes.find(m => m.width === selected?.width && m.height === selected?.height)
    readonly property color accent: diagram.tint(selected?.number || 1)
    readonly property bool editable: !busy && !trial && !!state?.token
    readonly property bool quick: editable && !dirty

    property var tvWindow: null
    property bool requestedFit: launchPage === "fit-tv"
    property bool choosing: false
    property string focusedTv: ""
    onChoosingChanged: if (!choosing) focusedTv = ""
    property string tvNotice: ""
    readonly property var tvPorts: Object.keys(state?.tvFits || {})
    readonly property var fit: state?.tvFits?.[port]
    function openFit() {
        if (!quick || !fit || tvWindow) return
        const candidates = Quickshell.screens.filter(s => s.name === port)
        if (candidates.length !== 1) {
            notice = "Select the TV again after it wakes up."
            return
        }
        const surface = Qt.createComponent(Qt.resolvedUrl("tv/Surface.qml"))
        if (surface.status !== Component.Ready) {
            notice = "Fit to TV needs a supported Wayland desktop."
            return
        }
        tvWindow = surface.createObject(page, { rootPath:ui.rootPath, port,
            layoutToken:state.token, output:candidates[0] })
        if (!tvWindow) notice = "Couldn’t open Fit to TV. Refresh Displays and try again."
    }
    function chooseTv() {
        requestedFit = false
        if (tvPorts.length === 1) {
            port = tvPorts[0]
            openFit()
        } else if (tvPorts.length) {
            choosing = true
            notice = "Select your TV to adjust the visible edges of the desktop."
            Qt.callLater(() => { if (choosing) targets.itemAt(0)?.forceActiveFocus(Qt.TabFocusReason) })
        } else {
            notice = "Fit to TV needs an awake external screen with its own desktop and TV fit support."
        }
    }
    Connections {
        target: page.tvWindow
        function onFinished(kept, message) {
            const window = page.tvWindow
            page.tvWindow = null
            window?.destroy()
            page.tvNotice = message
            page.refresh()
        }
    }

    function focusFirst() {
        if (!visible) return
        if (trial) undo.forceActiveFocus(Qt.TabFocusReason)
        else if (active.length) diagram.focusFirst()
    }
    function refresh() {
        if (busy || !visible) return
        if (worker.running) send("read")
        else {
            pending = "read"
            timeout.restart()
            worker.command = ["python3", "-IB", ui.rootPath + "/core/lib/run.py",
                              ui.rootPath + "/hardware/lib/displays.py", "panel", launched || requestedFit ? "" : launchPage]
            launched = true
            worker.running = true
        }
    }
    function send(op) {
        if (busy || !worker.running) return
        const message = {op}
        if (op !== "read") message.token = state.token
        if (op === "try") message.screens = screens.map(s => ({
            port: s.port, x: s.x, y: s.y, width: s.width, height: s.height,
            rate: s.rate, scale: s.scale, off: s.off, mirror: s.mirror
        }))
        pending = op
        timeout.restart()
        worker.write(JSON.stringify(message) + "\n")
    }
    function failed() {
        timeout.stop()
        pending = ""
        state = null
        screens = []
        notice = "Lost contact with your displays. Refresh to check the current layout."
    }
    function receive(line) {
        let data
        try { data = JSON.parse(line) } catch (e) { failed(); return }
        if (!Array.isArray(data?.screens)) { failed(); return }
        timeout.stop()
        const first = !state, wasTrial = trial
        const preserve = dirty && !data.seconds && state.token === data.token &&
                         JSON.stringify(data.screens) === JSON.stringify(state.screens)
        const stale = dirty && !preserve && !data.seconds
        if (state?.token !== data.token) choosing = false
        state = data
        seconds = Math.ceil(data.seconds || 0)
        if (!preserve) screens = data.screens
        if (!selected || selected.off) port = active[0]?.port || ""
        notice = tvNotice || data.notice || (stale ? "Displays changed. Check the new layout before editing." : "")
        pending = ""
        if (trial) countdown.restart()
        else countdown.stop()
        tvNotice = ""
        if (first && requestedFit) Qt.callLater(chooseTv)
        else if (first || wasTrial !== trial) Qt.callLater(focusFirst)
    }
    function draft(list) {
        if (!editable) return
        notice = ""
        choosing = false
        screens = list
    }
    function edit(fields) {
        if (!editable || !selected) return
        const list = screens.map(s => s === selected ? Object.assign({}, s, fields) : s)
        draft(diagram.resize(list))
    }
    function resolution(m) { return m.width + " × " + m.height }
    function hz(rate) { return Number(rate.toFixed(3)) + " Hz" }
    function zoom(scale) { return Number((scale*100).toFixed(2)) + "%" }
    function changeMode(m) {
        if (!m) return
        const closest = (values, n) => values.reduce((a, b) => Math.abs(a-n) <= Math.abs(b-n) ? a : b)
        const rate = closest(m.rates, selected.rate)
        const scale = closest(m.scales, selected.scale)
        edit({width: m.width, height: m.height, rate, scale})
    }
    function reveal(item) {
        const y = item.mapToItem(view.contentItem, 0, 0).y
        if (y < view.contentY) view.contentY = Math.max(0, y-8)
        else if (y + item.height > view.contentY + view.height)
            view.contentY = Math.min(view.contentHeight-view.height, y+item.height-view.height+8)
    }

    Component.onCompleted: Qt.callLater(refresh)
    Keys.onEscapePressed: event => {
        event.accepted = trial || dirty || choosing
        if (event.isAutoRepeat || busy) return
        if (trial) send("undo")
        else if (choosing) { choosing = false; notice = "" }
        else if (dirty) draft(state.screens)
    }
    Process {
        id: worker
        stdinEnabled: true
        stdout: SplitParser { onRead: data => page.receive(data) }
        Component.onDestruction: stdinEnabled = false
        onExited: if (page.visible && (page.busy || !page.state || page.screens.length)) page.failed()
    }
    Timer {
        id: timeout
        interval: 20000
        onTriggered: { worker.running = false; page.failed() }
    }
    Timer {
        id: countdown
        interval: 1000
        repeat: true
        onTriggered: {
            if (page.seconds > 0) page.seconds--
            if (!page.seconds) {
                stop()
                // The worker owns the deadline and rolls back even if this page closes.
                if (!page.busy) page.refresh()
            }
        }
    }

    component Action: Chip {
        size: 14 + page.extra
        height: 38 + page.extra
    }
    component QuickAction: Action {
        required property string operation
        objectName: "display-" + operation
        enabled: page.quick
        onClicked: page.send(operation)
        onActiveFocusChanged: if (activeFocus) page.reveal(this)
    }
    component Setting: Item {
        id: field
        required property string title
        required property string current
        required property var choices
        required property string name
        signal changed(int index)
        width: parent.width
        height: 40 + page.extra + (compact ? label.height+4 : 0)
        readonly property bool compact: width < 292 + page.extra*12
        Ink {
            id: label
            y: field.compact ? 0 : (parent.height-height)/2
            text: field.title
            pixels: 14 + page.extra
            color: page.ui.dim
        }
        ComboBox {
            id: pick
            objectName: "display-" + field.name
            height: 40 + page.extra
            anchors.bottom: parent.bottom
            anchors.right: parent.right
            width: field.compact ? parent.width : parent.width - 118 - page.extra*7
            model: field.choices
            currentIndex: field.choices.indexOf(field.current)
            enabled: page.editable && count > 0
            displayText: field.current
            Accessible.name: field.title
            font.family: "Inter"
            font.pixelSize: 15 + page.extra
            font.weight: Font.DemiBold
            focusPolicy: Qt.StrongFocus
            wheelEnabled: false
            palette.text: "#f3f7ff"
            palette.windowText: "#f3f7ff"
            palette.buttonText: "#f3f7ff"
            palette.base: "#0f1c30"
            palette.window: "#0f1c30"
            palette.button: "#16253a"
            palette.highlight: "#28445d"
            palette.highlightedText: "white"
            leftPadding: 13
            rightPadding: 31
            background: Rectangle {
                color: pick.hovered || pick.activeFocus ? "#1d3248" : "#0a1627"
                radius: 5
                border.width: pick.activeFocus ? 2 : 1
                border.color: pick.activeFocus ? "white" : Qt.alpha(page.accent, pick.hovered ? .9 : .42)
            }
            contentItem: Ink {
                text: pick.displayText
                font: pick.font
                wrapMode: Text.NoWrap
                elide: Text.ElideRight
            }
            indicator: Item {
                x: pick.width-27; y: (pick.height-height)/2
                width: 14; height: 12
                visible: pick.count > 0
                Rectangle { x: 0; y: 5; width: 9; height: 2; rotation: 42; color: page.accent }
                Rectangle { x: 6; y: 5; width: 9; height: 2; rotation: -42; color: page.accent }
            }
            onActivated: index => field.changed(index)
            onActiveFocusChanged: if (activeFocus) page.reveal(field)
        }
    }

    Flickable {
        id: view
        width: parent.width
        height: Math.max(0, footer.y-page.gap)
        contentWidth: width
        contentHeight: Math.max(height, actions.y+actions.height)
        visible: !!page.active.length
        boundsBehavior: Flickable.StopAtBounds
        flickableDirection: Flickable.VerticalFlick
        clip: true
        ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }
        readonly property real span: width-10
        readonly property real area: Math.max(316 + page.extra*10, (page.choosing ? choices.height : settings.height)+36, height-actions.height-page.gap)
        Item {
            id: stage
            width: page.stacked ? view.span : view.span-inspector.width-page.gap
            height: page.stacked ? 272 + page.extra*8 : view.area
            Jewel { anchors.fill: parent; hue: "#66d9ff"; glass: page.ui.glass }
            Ink {
                x: 21; y: identify.y
                height: identify.height
                width: identify.x-x-6
                font.weight: Font.Bold
                Accessible.role: Accessible.Heading
                pixels: 19 + page.extra
                text: diagram.mirrored ? "Mirrored desktop" : page.active.length > 1 ? "Arrange screens" : "Your screen"
                elide: Text.ElideRight
                maximumLineCount: 1
            }
            Action {
                id: identify
                objectName: "display-identify"
                x: stage.width-width-16; y: 13
                enabled: page.editable
                text: "Identify"
                picked: true
                hint: "Show these numbers on your screens"
                onClicked: page.send("identify")
                onActiveFocusChanged: if (activeFocus) page.reveal(this)
            }
            DisplayMap {
                id: diagram
                x: 10; y: identify.y+identify.height+6
                width: stage.width-2*x
                height: instruction.y-y-5
                screens: page.screens
                selected: page.choosing && page.focusedTv ? page.focusedTv : page.port
                locked: !page.editable
                extra: page.extra
                onPicked: port => {
                    page.choosing = false
                    page.port = port
                    page.reveal(diagram)
                }
                onPlaced: list => page.draft(list)
            }
            Ink {
                id: instruction
                x: 16; y: stage.height-height-15
                width: stage.width-2*x
                horizontalAlignment: Text.AlignHCenter
                pixels: 14 + page.extra
                color: page.ui.dim
                text: diagram.mirrored ? "Each screen shows the same desktop."
                      : page.active.length === 1 ? (page.laptop?.off ? "The laptop screen is off." : "Connect another screen to extend or mirror.")
                      : page.trial ? "Check that your pointer crosses where the screens meet."
                      : "Drag screens to match your desk, or use Tab and the arrow keys."
            }
        }

        Item {
            id: inspector
            x: page.stacked ? 0 : view.span-width
            y: page.stacked ? stage.height+page.gap : 0
            width: page.stacked ? view.span : Math.min(480, Math.max(364 + page.extra*14, view.span*.35))
            height: Math.max((page.choosing ? choices.height : settings.height)+36, page.stacked ? 0 : view.area)
            Jewel { anchors.fill: parent; hue: page.accent; glass: page.ui.glass; lit: true; artBottom: 72 }
            Column {
                id: choices
                x: 20; y: Math.round((parent.height-height)/2)
                width: parent.width-2*x
                visible: page.choosing
                spacing: 12
                Ink {
                    width: parent.width
                    text: "Which screen is your TV?"
                    pixels: 20 + page.extra
                    font.weight: Font.Bold
                    Accessible.role: Accessible.Heading
                }
                Ink {
                    width: parent.width
                    text: "Identify shows a number on each screen. Choose the one with cut-off edges."
                    pixels: 14 + page.extra
                    color: page.ui.dim
                }
                Repeater {
                    id: targets
                    model: page.active.filter(s => page.tvPorts.includes(s.port))
                    Action {
                        required property var modelData
                        objectName: "fit-" + modelData.port
                        width: choices.width
                        height: 46 + page.extra
                        text: modelData.number + "   ·   " + modelData.label + "   ·   " + modelData.port
                        accent: diagram.tint(modelData.number)
                        picked: true
                        enabled: page.quick
                        onClicked: {
                            page.port = modelData.port
                            page.choosing = false
                            page.openFit()
                        }
                        onActiveFocusChanged: if (activeFocus) {
                            page.focusedTv = modelData.port
                            page.reveal(this)
                        }
                    }
                }
                Action {
                    text: "Cancel"
                    onClicked: { page.choosing = false; page.notice = ""; page.focusFirst() }
                    onActiveFocusChanged: if (activeFocus) page.reveal(this)
                }
            }

            Column {
                id: settings
                visible: !page.choosing
                x: 20; y: Math.round((parent.height-height)/2)
                width: parent.width-2*x
                spacing: 12
                Row {
                    width: parent.width
                    spacing: 14
                    Item {
                        width: 46; height: 48
                        Rectangle {
                            anchors.centerIn: parent
                            rotation: 45
                            width: 32; height: 32
                            color: page.accent
                        }
                        Ink {
                            anchors.centerIn: parent
                            text: page.selected?.number || ""
                            pixels: 21 + page.extra
                            font.weight: Font.Black
                            color: "#081526"
                        }
                    }
                    Column {
                        width: parent.width-60
                        anchors.verticalCenter: parent.verticalCenter
                        spacing: 2
                        Ink {
                            width: parent.width
                            text: page.selected?.label || ""
                            font.weight: Font.Bold
                            pixels: 20 + page.extra
                            Accessible.role: Accessible.Heading
                            maximumLineCount: 1; elide: Text.ElideRight
                        }
                        Ink {
                            width: parent.width
                            text: page.selected ? page.selected.port + "   ·   " +
                                  diagram.box(page.selected).w + " × " + diagram.box(page.selected).h + (page.fit?.active ? " desktop" : " usable") : ""
                            color: page.accent
                            pixels: 13 + page.extra
                            maximumLineCount: 1; elide: Text.ElideRight
                        }
                    }
                }
                Setting {
                    title: "Resolution"
                    name: "resolution"
                    current: page.selected ? page.resolution(page.selected) : ""
                    choices: page.modes.map(m => page.resolution(m))
                    onChanged: index => page.changeMode(page.modes[index])
                }
                Setting {
                    title: "Refresh rate"
                    name: "rate"
                    current: page.selected ? page.hz(page.selected.rate) : ""
                    choices: (page.mode?.rates || []).map(r => page.hz(r))
                    onChanged: index => page.edit({rate: page.mode.rates[index]})
                }
                Setting {
                    title: "Zoom"
                    name: "zoom"
                    current: page.selected ? page.zoom(page.selected.scale) : ""
                    choices: (page.mode?.scales || []).map(z => page.zoom(z))
                    onChanged: index => page.edit({scale: page.mode.scales[index]})
                }
                Ink {
                    width: parent.width
                    text: "Faster refresh smooths motion but asks more of your graphics chip. Zoom trades space for larger text."
                    pixels: 13 + page.extra
                    color: page.ui.dim
                }
                Row {
                    visible: page.tvPorts.length > 0 && !page.choosing
                    width: parent.width
                    spacing: 12
                    Action {
                        id: fitButton
                        objectName: "display-fit-tv"
                        text: "Fit to TV"
                        enabled: page.quick
                        accent: page.accent
                        picked: true
                        hint: page.dirty ? "Keep or discard your layout edits first." : "Set the visible edges of a TV."
                        onClicked: page.fit ? page.openFit() : page.chooseTv()
                        onActiveFocusChanged: if (activeFocus) page.reveal(this)
                    }
                    Ink {
                        width: parent.width - fitButton.width - parent.spacing
                        anchors.verticalCenter: parent.verticalCenter
                        pixels: 13 + page.extra
                        color: page.fit?.active ? page.accent : page.ui.dim
                        text: page.fit?.active ? "Visible area  ·  " + page.fit.active.width + " × " + page.fit.active.height
                            : page.fit?.offer ? "Check the saved edges for this TV."
                            : !page.fit ? "Set the edges of an external screen."
                            : "Bring cut-off edges back into view."
                    }
                }
            }
        }

        Flow {
            id: actions
            y: inspector.y+inspector.height+page.gap
            width: view.span
            spacing: 8
            Ink {
                text: "Try for 15 seconds"
                height: 38 + page.extra
                rightPadding: 6
                font.weight: Font.DemiBold
                pixels: 14 + page.extra
                color: page.ui.dim
            }
            QuickAction {
                visible: page.active.length > 1
                operation: diagram.mirrored ? "extend" : "mirror"
                text: diagram.mirrored ? "Extend desktop" : "Mirror desktop"
            }
            QuickAction {
                visible: !!page.laptop && page.screens.some(s => !s.internal && !s.off)
                readonly property bool source: page.active.some(s => s.mirror === page.laptop?.port)
                enabled: page.quick && !source
                hint: source ? "Extend your desktop first so another screen stays on." : ""
                operation: page.laptop?.off ? "laptop-on" : "laptop-off"
                text: page.laptop?.off ? "Laptop screen on" : "Laptop screen off"
            }
            QuickAction {
                operation: "restore"
                enabled: page.quick && !!page.state?.saved
                text: "Restore saved layout"
                hint: page.state?.saved ? "" : "No saved layout for these screens"
            }
            QuickAction {
                operation: "reset"
                text: "Reset to original"
                hint: "Keep this change to forget the saved layout for these screens."
            }
        }
    }
    Ink {
        visible: !view.visible
        anchors.centerIn: parent
        width: parent.width-36
        text: page.pending ? "Checking displays…" : page.notice || "No active screens found. Refresh to check again."
        horizontalAlignment: Text.AlignHCenter
        pixels: 17 + page.extra
    }
    Item {
        id: footer
        visible: view.visible
        width: page.width-10
        y: page.height-height
        height: 14 + (vertical ? status.height+8+buttons.height : Math.max(buttons.height, status.height))
        readonly property bool vertical: width-buttons.width < 280
        Rectangle {
            width: parent.width
            height: page.trial ? 3 : 1
            color: "#34506a"
            Rectangle {
                visible: page.trial
                width: parent.width * Math.min(1, page.seconds/15)
                height: parent.height
                color: page.ui.amber
            }
        }
        Column {
            id: status
            y: footer.vertical ? 14 : 14 + (footer.height-14-height)/2
            spacing: 3
            width: footer.vertical ? parent.width : buttons.x-12
            Ink {
                width: parent.width
                font.weight: Font.Bold
                pixels: 16 + page.extra
                text: page.trial ? (page.seconds ? "Keep this layout?  Undo in " + page.seconds + " s" : "Checking layout…")
                      : page.busy ? "Checking displays…" : page.dirty ? "Preview only" : "Current layout"
                color: page.trial ? page.ui.amber : page.dirty ? "#70ffff" : "#f3f7ff"
            }
            Ink {
                width: parent.width
                pixels: 14 + page.extra
                color: page.notice && !page.trial ? page.ui.amber : page.ui.dim
                text: page.notice || (page.trial ? (page.state.reset ? "Keeping this change erases the saved layout for these screens."
                          : page.state.savable ? "Keep saves this layout. Leaving now undoes the change."
                          : "Keep applies only to this session. Leaving now undoes the change.")
                      : page.dirty ? "Try your edits for 15 seconds, or discard them to use a preset."
                      : page.state?.savable ? "Keep a change to save it for these screens."
                      : "Changes apply to this session only.")
                onTextChanged: if (page.notice && visible) Accessible.announce(page.notice)
            }
        }
        // Bind positions directly. A quick second click on Try must land on Undo,
        // including the first frame after the worker starts a preview.
        Item {
            id: buttons
            width: apply.width + (undo.visible ? 10 + undo.width : 0)
            height: apply.height
            x: footer.width-width
            y: footer.vertical ? status.y+status.height+8 : 14 + (footer.height-14-height)/2
            Action {
                id: undo
                x: page.trial ? apply.width + 10 : 0
                width: page.trial ? 120 + page.extra*6 : 88 + page.extra*5
                objectName: page.trial ? "display-undo" : "display-discard"
                visible: page.trial || page.dirty
                enabled: !page.busy && (!page.trial || page.seconds > 0)
                text: page.trial ? "Undo" : "Discard"
                onClicked: {
                    if (page.trial) page.send("undo")
                    else { page.draft(page.state.screens); page.focusFirst() }
                }
            }
            Action {
                id: apply
                x: page.trial || !undo.visible ? 0 : undo.width + 10
                width: page.trial ? 88 + page.extra*5 : 120 + page.extra*6
                objectName: page.trial ? "display-keep" : "display-try"
                text: page.trial ? "Keep" : "Try changes"
                enabled: !page.busy && (page.trial ? page.seconds > 0 : page.dirty)
                primary: enabled
                onClicked: page.send(page.trial ? "keep" : "try")
            }
        }
    }
}
