import QtQuick
import QtTest
import Quickshell

ShellRoot {
    id: shell
    property int step: 0
    property int ticks: 0
    property string route: ""
    property int returns: 0
    readonly property var ui: loader.item
    Window {
        id: window
        width: 616; height: 653
        visible: true
        Loader {
            id: loader
            anchors.fill: parent
            focus: true
            source: "file://" + Quickshell.env("HYPRBRO_ROOT") + "/hardware/ui/Hardware.qml"
            onLoaded: item.initialPage = "keyboard"
        }
        Connections {
            target: loader.item
            function onNavigateRequested(page) { shell.route = page }
            function onBackRequested() { shell.returns++ }
        }
    }
    TestEvent { id: events }
    function find(root, name) {
        if (root.visible && root.objectName === name) return root
        for (const child of root.children || []) {
            const result = find(child, name)
            if (result) return result
        }
        return null
    }
    function click(name) {
        const target = find(ui, name)
        return target && target.enabled &&
            events.mouseClick(target, target.width/2, target.height/2, Qt.LeftButton, Qt.NoModifier, -1)
    }
    function advance() { step++; ticks = 0 }
    Timer {
        interval: 80; repeat: true; running: true
        onTriggered: {
            if (++shell.ticks > 35) {
                console.error("HARDWARE_FAIL", shell.step, shell.ui?.notice, shell.ui?.group, shell.route)
                Qt.quit()
                return
            }
            const ui = shell.ui
            if (!ui || ui.busy || !ui.snapshot) return
            switch (shell.step) {
            case 0:
                if (ui.selected?.kind === "keyboard" && shell.click("open-caps")) shell.advance()
                break
            case 1:
                if (shell.route === "caps" && shell.click("open-shortcuts")) shell.advance()
                break
            case 2:
                if (shell.route === "shortcuts" && shell.click("back")) shell.advance()
                break
            case 3:
                if (ui.atHome && shell.click("network-wifi")) shell.advance()
                break
            case 4:
                if (ui.selected?.kind === "wifi" && shell.click("open-wifi")) shell.advance()
                break
            case 5:
                if (shell.route === "wifi" && shell.click("back")) {
                    ui.glass = true
                    ui.enlarged = true
                    window.width = 1280; window.height = 720
                    shell.advance()
                }
                break
            case 6:
                if (shell.click("card-mouse")) shell.advance()
                break
            case 7:
                if (ui.selected?.kind === "mouse" && shell.find(ui, "open-fit") && shell.find(ui, "open-cursor") && shell.find(ui, "open-mouse")
                        && shell.click("refresh")) shell.advance()
                break
            case 8:
                if (ui.selected?.kind === "mouse" && shell.click("back")) shell.advance()
                break
            case 9:
                if (ui.atHome && events.keyClick(Qt.Key_Return, Qt.NoModifier, -1)) shell.advance()
                break
            case 10:
                if (ui.selected?.kind === "mouse" && shell.click("open-cursor")) shell.advance()
                break
            case 11:
                if (shell.click("open-mouse")) shell.advance()
                break
            case 12:
                if (ui.selected?.kind === "mouse") {
                    ui.receive(JSON.stringify({products: ui.snapshot.products,
                                              devices: ui.devices.filter(d => d.kind !== "mouse")}))
                    shell.advance()
                }
                break
            case 13:
                if (!ui.selected && ui.notice && !shell.find(ui, "card-mouse")) {
                    ui.initialPage = "dock"
                    shell.advance()
                }
                break
            case 14:
                if (ui.group === "dock" && !ui.rows.length && !ui.notice && shell.click("back")) shell.advance()
                break
            case 15:
                if (ui.atHome) {
                    window.width = 900; window.height = 600
                    ui.receive(Quickshell.env("OWNER_REPLY"))
                    ui.initialPage = "mic"
                    shell.advance()
                }
                break
            case 16:
                if (ui.selected?.kind === "input" && shell.click("open-mixer")) shell.advance()
                break
            case 17:
                if (shell.route === "mixer") { ui.initialPage = "bluetooth"; shell.advance() }
                break
            case 18:
                if (ui.selected?.kind === "bluetooth" && shell.click("open-bluetooth")) shell.advance()
                break
            case 19:
                if (shell.route === "bluetooth") { ui.initialPage = "display"; shell.advance() }
                break
            case 20:
                if (ui.selected?.kind === "display" && !shell.find(ui, "open-appearance")
                        && shell.click("open-afterglow")) shell.advance()
                break
            case 21:
                if (shell.route === "afterglow") {
                    const dock = JSON.parse(Quickshell.env("OWNER_REPLY"))
                    dock.devices.find(d => d.kind === "display").facts = ["DisplayLink"]
                    ui.receive(JSON.stringify(dock))
                    if (!shell.find(ui, "open-appearance")) return
                    ui.initialPage = "ethernet"
                    shell.advance()
                }
                break
            case 22:
                if (ui.selected?.attention && shell.find(ui, "deviceFacts")?.text.includes("1,000 Mb/s")) {
                    ui.initialPage = "printer"
                    shell.advance()
                }
                break
            case 23:
                if (ui.selected?.queue?.jobs[0].state === "Held"
                        && events.keyClick(Qt.Key_Escape, Qt.NoModifier, -1)) shell.advance()
                break
            case 24:
                if (ui.atHome) {
                    ui.receive(JSON.stringify({products: ui.snapshot.products, devices: []}))
                    shell.advance()
                }
                break
            case 25:
                if (!ui.rows.length && shell.click("network-bluetooth")) shell.advance()
                break
            case 26:
                if (shell.route === "bluetooth" && shell.click("network-wifi")) shell.advance()
                break
            case 27:
                if (shell.route === "wifi" && shell.click("network-ethernet")) shell.advance()
                break
            case 28:
                if (ui.group === "ethernet" && !ui.selected && shell.click("back")) shell.advance()
                break
            case 29:
                if (ui.atHome && shell.click("find-printer")) shell.advance()
                break
            case 30:
                if (ui.group === "printer" && !ui.printSteps && !ui.busy && shell.click("back")) shell.advance()
                break
            case 31:
                if (ui.atHome && shell.click("back")) shell.advance()
                break
            case 32:
                if (shell.returns === 1) {
                    ui.receive(JSON.stringify({products: ui.snapshot.products, devices: [
                        {kind: "dock", name: "Test screen", state: "Connected", destination: "dock",
                         facts: [], active: true, attached: true, handle: "current-desk"}
                    ]}))
                    ui.initialPage = "dock"
                    shell.advance()
                }
                break
            case 33:
                if (ui.selected?.kind === "dock" && shell.click("open-desk")) shell.advance()
                break
            case 34:
                if (shell.ticks > 2) {
                    ui.receive(JSON.stringify({products: ui.snapshot.products, devices: [
                        {kind: "drive", name: "Ultra", state: "Attached", destination: "files",
                         facts: ["16.0 GB"], active: false, attached: true, handle: "stick"}
                    ]}))
                    ui.initialPage = "drive"
                    shell.advance()
                }
                break
            case 35:
                if (ui.selected?.kind === "drive" && shell.find(ui, "open-files") && shell.click("open-eject")) {
                    if (!ui.ejecting) return
                    shell.advance()
                }
                break
            case 36:
                // The guarded worker answered. The last word stays after the drive leaves the list.
                if (!ui.ejecting && ui.notice.includes("drive")) {
                    ui.receive(JSON.stringify({driveNotice: "SANDISK is safe to unplug.", done: true}))
                    ui.receive(JSON.stringify({products: ui.snapshot.products, devices: []}))
                    shell.advance()
                }
                break
            case 37:
                if (!ui.selected && ui.notice === "SANDISK is safe to unplug.") {
                    console.log("HARDWARE_PASS")
                    Qt.quit()
                }
                break
            }
        }
    }
}
