import QtQuick
import "."
import QtQuick.Controls
import Quickshell
import Quickshell.Io
import "Devices.js" as Devices
import "PrintText.js" as PrintText

// One page for the Toggles loader and direct Hardware entrances.
FocusScope {
    id: panel
    implicitWidth: 1248
    implicitHeight: 653
    property string initialPage: ""
    property bool glass: true
    property bool enlarged: false
    property bool reducedMotion: true
    signal backRequested()
    signal navigateRequested(string page)

    readonly property int extra: enlarged ? 3 : 0
    readonly property bool small: width < 800
    readonly property int pad: small ? 14 : width < 1080 ? 18 : 24
    readonly property int gap: width < 1080 ? 10 : 14
    readonly property color dim: "#b2c4d8"
    readonly property color amber: "#ffbf6a"
    readonly property string rootPath: Quickshell.env("HYPRBRO_ROOT") || ""
    property var snapshot: null
    property string selectedHandle: ""
    property string group: ""
    property string notice: ""
    property bool busy: false
    property bool ready: false
    property bool openInitial: true
    property bool arranging: false
    property string displayAction: ""
    function openDisplays(action = "") {
        if (pendingPrint || printSteps) return
        notice = ""
        openInitial = false
        displayAction = action
        arranging = true
    }
    function startPage() {
        if (initialPage === "displays" || initialPage.startsWith("display-"))
            openDisplays(initialPage.slice(8))
        else refresh()
    }
    property bool refreshOnReturn: false
    property string pendingPrint: ""
    // What the drive's owner said last. It outlives the refresh that follows when the drive leaves the list.
    property string driveNotice: ""
    property bool driveDone: false
    property bool ejecting: false
    property int driverProgress: 0
    function cancelDriver() {
        if (pendingPrint === "driver" && driverProgress < 101) {
            driverProgress = -1
            reader.write("cancel-driver\n")
        }
    }
    property string afterRefresh: ""
    readonly property var printing: snapshot?.printing
    readonly property var review: printing?.review
    readonly property var findPrinter: printing?.choices.find(item => item.op === "hardware.printer.find")
    readonly property bool printSteps: !!review || ["advertisement_only", "printer_attributes"].includes(printing?.proof)
    readonly property bool printerPage: printSteps || selected?.kind === "printer"
    readonly property var devices: snapshot?.devices || []
    readonly property var rows: devices.filter(d => Devices.belongs(d, group))
    readonly property var selected: selectedHandle ? devices.find(d => d.handle === selectedHandle) : null
    readonly property bool atHome: !arranging && !selectedHandle && group === "" && !printSteps
    readonly property string brand: snapshot?.products?.devices || ""

    function refresh() {
        if (arranging) { displayView.item?.refresh(); return }
        if (busy || !visible) return
        busy = true
        notice = ""
        expiry.stop()
        timeout.interval = 20000
        timeout.restart()
        if (!reader.running) reader.running = true
        else reader.write("read\n")
    }

    function printRequest(message) {
        if (busy || !visible || !reader.running) return
        busy = true
        expiry.stop()
        notice = ""
        driverProgress = 0
        pendingPrint = message.op
        timeout.interval = message.op === "driver" ? 900000 : 40000
        timeout.restart()
        reader.write(JSON.stringify(message) + "\n")
    }

    function find() {
        if (busy || printSteps) return
        if (findPrinter) choosePrint(findPrinter)
        else {
            notice = ""
            selectedHandle = ""
            group = "printer"
            if (rows.length) notice = "Driverless setup is unavailable in this session. No search has started."
            Qt.callLater(focusHome)
        }
    }

    function connection(link) {
        if (busy || !atHome) return
        if (link.handle) show(link)
        else if (link.kind === "ethernet" || devices.some(d => d.kind === link.kind)) enter(link.kind)
        else openControls(link.kind)
    }

    function openControls(kind) {
        if (busy || printSteps || !["wifi", "bluetooth"].includes(kind)) return
        refreshOnReturn = true
        navigateRequested(kind)
    }

    function choosePrint(choice) {
        if (choice && printing?.choices.some(c => c.key === choice.key))
            printRequest({op: "select", choice: choice.key})
    }

    function confirmPrint() {
        if (review) printRequest({op: "accept", review: review.key})
    }

    function receive(line) {
        if (!visible) return
        let data
        try { data = JSON.parse(line) } catch (e) { failed(); return }
        if (Number.isInteger(data?.driverProgress)) {
            if (driverProgress !== -1) driverProgress = data.driverProgress
            return
        }
        if (typeof data?.driveNotice === "string") {
            notice = driveNotice = data.driveNotice
            driveDone = data.done === true
            ejecting = data.waiting === true
            return
        }
        if (!data || !Array.isArray(data.devices) || data.error) { failed(); return }
        const returning = printSteps
        const newQueue = review?.effect.new_queue?.replace(/-bros-[a-f0-9]{24}$/, "")   // as the list shows it
        const requested = pendingPrint
        pendingPrint = ""
        expiry.stop()
        timeout.stop()
        busy = false
        notice = requested === "accept" && data.printing?.status === "closed"
               ? "Print access ended. Check the printer before trying again."
               : data.driverNotice || PrintText.notice(data.printing) || afterRefresh || driveNotice
        afterRefresh = ""
        snapshot = data
        if (requested === "driver" && data.driverFocus) selectedHandle = data.driverFocus
        if (printSteps) {
            expiry.interval = Math.max(1, (printing.expires - printing.as_of) * 1000)
            expiry.restart()
            Qt.callLater(() => { if (printView.item) printView.item.focusFirst() })
            return
        }
        if (printing?.status === "verified" && printing.proof === "private_queue_accepting_jobs") {
            selectedHandle = ""
            group = "printer"
            // Highlight only an exact, unique readback. A title never authorizes an action.
            const added = rows.filter(d => d.name === newQueue)
            if (added.length === 1) home.currentHandle = added[0].handle
            Qt.callLater(focusHome)
        }
        if (openInitial) {
            openInitial = false
            enter(initialPage)
        } else if (selectedHandle && !selected) {
            selectedHandle = ""
            if (!notice) notice = "This device is no longer listed. Refresh to check again."
            Qt.callLater(focusHome)
        } else if (returning || requested) {
            Qt.callLater(() => {
                if (printView.item) printView.item.focusFirst()
                else focusHome()
            })
        }
    }

    function failed() {
        timeout.stop()
        busy = false
        snapshot = null
        selectedHandle = ""
        expiry.stop()
        ejecting = false
        driveNotice = ""
        notice = pendingPrint === "accept" ? "Couldn’t verify the result. Check the printer before trying again."
                                           : "Couldn’t read the devices. Refresh to try again."
        pendingPrint = ""
    }

    function enter(page) {
        if (!snapshot) return
        if (printSteps && !busy) refresh()
        notice = driveNotice = ""
        selectedHandle = ""
        group = Devices.filterFor(page)
        if (group && rows.length === 1) {
            const first = rows[0]
            group = ""
            show(first)
        } else {
            Qt.callLater(focusHome)
        }
    }

    function show(device) {
        if (pendingPrint || !device || !devices.some(d => d.handle === device.handle)) return
        notice = driveNotice = ""
        selectedHandle = device.handle
        Qt.callLater(() => { if (selected && details.item) details.item.focusFirst() })
    }

    function focusHome() {
        if (!visible || selected) return
        if (home.visible && (rows.length || atHome)) home.focusFirst()
        else refreshButton.forceActiveFocus(Qt.TabFocusReason)
    }

    function back() {
        if (arranging) {
            arranging = false
            if (!snapshot) refresh()
            else if (selected) Qt.callLater(() => details.item?.focusFirst())
            else Qt.callLater(focusHome)
            return
        }
        if (pendingPrint) return
        if (printSteps) { refresh(); return }
        if (atHome) { backRequested(); return }
        notice = driveNotice = ""
        if (selectedHandle) selectedHandle = ""
        else group = ""
        Qt.callLater(focusHome)
    }

    function follow(page) {
        if (!selected || !Devices.links(selected).some(link => link.page === page)) return
        if (page === "displays") { openDisplays(); return }
        if (page === "files" || page === "eject") {
            if (busy || ejecting || !reader.running) return
            notice = driveNotice = ""
            ejecting = page === "eject"
            reader.write(JSON.stringify({op: page, handle: selectedHandle}) + "\n")
            return
        }
        refreshOnReturn = true
        if (page === "desk")
            Quickshell.execDetached([rootPath + "/bin/bro", "bigbro", "desk"])
        else if (page === "cursor" || page === "mouse")
            Quickshell.execDetached([rootPath + "/bin/bro", "studio", page === "cursor" ? "fit" : page])
        else
            navigateRequested(page)
    }

    function stop() {
        expiry.stop()
        pendingPrint = ""
        afterRefresh = ""
        driveNotice = ""
        ejecting = false
        timeout.stop()
        if (reader.running) reader.running = false
        busy = false
        snapshot = null
        selectedHandle = ""
        arranging = false
        openInitial = true
        refreshOnReturn = false
    }

    onInitialPageChanged: {
        if (!ready) return
        arranging = false
        if (initialPage === "displays" || initialPage.startsWith("display-")) startPage()
        else if (snapshot) enter(initialPage)
        else { openInitial = true; refresh() }
    }
    onVisibleChanged: {
        if (!ready) return
        if (visible) startPage()
        else stop()
    }
    Component.onCompleted: { ready = true; startPage() }
    Connections {
        target: panel.Window.window
        function onActiveChanged() {
            if (!panel.Window.window.active && panel.printSteps && !panel.busy) panel.refresh()
            if (panel.Window.window.active && panel.refreshOnReturn) {
                panel.refreshOnReturn = false
                panel.refresh()
            }
        }
    }
    Keys.onEscapePressed: event => { if (!event.isAutoRepeat) back(); event.accepted = true }
    Keys.onBackPressed: event => { if (!event.isAutoRepeat) back(); event.accepted = true }
    Keys.onPressed: event => {
        if (event.key === Qt.Key_F5) { refresh(); event.accepted = true }
    }

    Process {
        id: reader
        command: ["python3", "-IB", panel.rootPath + "/core/lib/run.py", panel.rootPath + "/hardware/lib/ui_inventory.py"]
        stdinEnabled: true
        stdout: SplitParser { onRead: data => panel.receive(data) }
        onExited: if (panel.visible && (panel.busy || panel.snapshot)) panel.failed()
    }
    Timer {
        id: expiry
        onTriggered: {
            panel.afterRefresh = "The review expired. Choose an action again."
            panel.refresh()
        }
    }
    Timer {
        id: timeout
        interval: 20000
        onTriggered: {
            reader.running = false
            panel.failed()
        }
    }

    Prism { id: pane; anchors.fill: parent; body: "#0b1524"; rays: .4; calm: panel.reducedMotion; answer: panel.group }
    Rectangle {
        x: pane.cut.x
        width: parent.width - x - pane.cut.y
        height: 3
        gradient: Gradient {
            orientation: Gradient.Horizontal
            GradientStop { position: 0; color: "#37e2fc" }
            GradientStop { position: 0.28; color: "#956cff" }
            GradientStop { position: 0.52; color: "#ff5097" }
            GradientStop { position: 0.78; color: "#ffbc50" }
            GradientStop { position: 1; color: "#5be7c4" }
        }
    }
    Item {
        id: header
        x: panel.pad
        width: panel.width - 2*x
        height: panel.small ? 72 : 78
        Row {
            id: mark
            visible: parent.width > 390
            anchors.verticalCenter: parent.verticalCenter
            spacing: 3
            x: 3
            Repeater {
                model: 3
                Rectangle {
                    required property int index
                    width: 5; height: 20; rotation: 22
                    color: ["#70ffff", "#b19aff", "#ff7fbd"][index]
                }
            }
        }
        Column {
            x: mark.visible ? 34 : 0
            width: Math.max(0, controls.x - x - 8)
            anchors.verticalCenter: parent.verticalCenter
            Ink {
                objectName: "brand"
                width: parent.width
                text: panel.arranging ? "Displays" : panel.brand || "Devices"
                pixels: (panel.small ? 20 : 23) + panel.extra
                font.weight: Font.Bold
                Accessible.role: Accessible.Heading
                maximumLineCount: 1; elide: Text.ElideRight
            }
            Ink {
                width: parent.width
                text: panel.arranging ? panel.brand || "Hardware" : panel.group ? Devices.title(panel.group) : "Devices"
                visible: panel.arranging || !!panel.brand
                pixels: 12 + panel.extra
                color: panel.dim
                maximumLineCount: 1; elide: Text.ElideRight
            }
        }
        Row {
            id: controls
            anchors.right: parent.right
            anchors.verticalCenter: parent.verticalCenter
            spacing: panel.small ? 7 : 12
            Chip {
                objectName: "arrange-displays"
                visible: panel.atHome
                enabled: !panel.busy
                text: "Displays"
                size: 13 + panel.extra
                height: 38
                picked: true
                onClicked: panel.openDisplays()
            }
            Chip {
                objectName: "find-printer"
                visible: panel.atHome || (!!panel.findPrinter && !panel.printSteps &&
                         (panel.group === "printer" || panel.selected?.kind === "printer"))
                enabled: !panel.busy
                text: "Find printer"
                size: 13 + panel.extra
                height: 38
                picked: true
                onClicked: panel.find()
            }
            Chip {
                id: refreshButton
                objectName: "refresh"
                text: panel.busy ? "Checking…" : "Refresh"
                size: 13 + panel.extra
                height: 38
                enabled: !panel.busy
                onClicked: panel.refresh()
            }
            Chip {
                id: backButton
                objectName: "back"
                enabled: !panel.pendingPrint
                text: "‹  " + (panel.arranging ? "Devices" : panel.printSteps ? "Back" : panel.atHome ? panel.snapshot?.products?.system_controls || "Back"
                                : panel.group && panel.selected ? Devices.title(panel.group) : "Devices")
                size: 13 + panel.extra
                height: 38
                picked: true
                onClicked: panel.back()
            }
        }
    }

    Ink {
        id: banner
        x: header.x; y: header.height
        width: header.width
        visible: !!panel.notice
        text: panel.notice
        onTextChanged: if (text) Accessible.announce(text)
        pixels: 14 + panel.extra
        color: panel.printing?.status === "verified" || panel.driveDone && panel.notice === panel.driveNotice ? "#7ceeca" : panel.amber
    }

    Item {
        x: header.x
        y: header.height + (banner.visible ? banner.height + panel.gap : 0)
        width: header.width
        height: Math.max(0, panel.height - y - panel.pad)
        Loader {
            id: displayView
            anchors.fill: parent
            active: panel.arranging && panel.visible
            sourceComponent: Component { Displays { ui: panel; launchPage: panel.displayAction } }
        }
        Home {
            id: home
            anchors.fill: parent
            ui: panel
            visible: !panel.arranging && !panel.printerPage && !panel.selected && (panel.rows.length > 0 || panel.atHome)
        }
        Loader {
            id: details
            anchors.fill: parent
            active: !panel.arranging && !!panel.selected && !panel.printerPage
            sourceComponent: Component { Detail { ui: panel } }
        }
        Loader {
            id: printView
            anchors.fill: parent
            active: panel.printerPage
            sourceComponent: Component { Printing { ui: panel } }
            onLoaded: Qt.callLater(() => { if (item) item.focusFirst() })
        }
        Column {
            width: Math.min(parent.width - 24, 460)
            visible: !panel.arranging && !panel.printerPage && !panel.rows.length
            x: (parent.width - width) / 2
            y: (parent.height - height - (home.strip ? 90 : 0)) / 2
            spacing: 14
            Item {
                width: parent.width
                height: Math.min(175, parent.parent.height * .31)
                visible: !panel.busy
                Jewel {
                    width: Math.min(parent.width, 350)
                    height: parent.height
                    anchors.centerIn: parent
                    hue: "#61ecea"; lit: true; showcase: true
                }
                Art {
                    anchors.centerIn: parent
                    height: parent.height * .81; width: height * 1.35
                    glass: panel.glass; hue: "#80f8f0"
                    kind: panel.group || "screen"
                }
            }
            Ink {
                width: parent.width
                horizontalAlignment: Text.AlignHCenter
                text: panel.busy ? "Checking devices…"
                      : !panel.snapshot ? "Device list unavailable"
                      : Devices.empty(panel.group, panel.snapshot)
                font.weight: Font.DemiBold
                Accessible.role: Accessible.Heading
                pixels: 19 + panel.extra
            }
            Ink {
                width: parent.width
                visible: !panel.busy
                horizontalAlignment: Text.AlignHCenter
                text: Devices.guidance(panel.group, panel.snapshot)
                color: panel.dim
                pixels: 15 + panel.extra
            }
            Chip {
                visible: ["wifi", "bluetooth"].includes(panel.group)
                objectName: "empty-" + panel.group
                anchors.horizontalCenter: parent.horizontalCenter
                text: panel.group === "wifi" ? "Open Wi-Fi" : "Open Bluetooth"
                enabled: !panel.busy
                onClicked: panel.openControls(panel.group)
            }
        }
    }
}
