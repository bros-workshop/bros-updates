import QtQuick
import QtQuick.Controls
import Quickshell
import Quickshell.Io

ShellRoot {
    id: app
    readonly property string rootPath: Quickshell.env("HYPRBRO_ROOT")
    readonly property var helper: ["python3", "-IB", rootPath + "/core/lib/run.py", rootPath + "/studio/system_controls.py"]
    property string area: Quickshell.env("TOGGLES_PAGE") || "home"
    property string device: Quickshell.env("HARDWARE_PAGE") || ""
    property string setting: Quickshell.env("TOGGLES_KEY") || ""
    property string cameFrom: "home"
    property var catalog: ({})
    property var readings: ({})
    property string error: ""
    property string changing: ""
    property int revision: 0
    property bool opening: false

    // A reply updates only the view that asked. One action is outstanding at a time.
    function run(args, callback) {
        const p = job.createObject(app, { command: helper.concat(args), done:callback })
        p.running = true
    }
    function refresh() {
        if (area !== "home" || changing || opening) return
        const ticket = ++revision
        run(["status"], (ok, data) => {
            if (ticket !== revision) return
            readings = ok && data ? data : ({})
        })
    }
    function changeRadio(which, value) {
        if (changing || opening || area !== "home") return
        revision++
        changing = which; error = ""
        run(["radio", which, value ? "on" : "off"], (ok, data, reason) => {
            changing = ""
            error = ok ? "" : reason
            refresh()
        })
    }
    function navigate(name, key="", option="") {
        if (opening || changing) return
        error = ""
        if (["hardware","caps","afterglow","clock","home-base","notifications","osd","launcher","home"].includes(name)) {
            if (area === "hardware" && ["caps","afterglow"].includes(name)) cameFrom = "hardware"
            else cameFrom = "home"
            if (name === "hardware") device = key
            if (name === "clock") setting = key
            area = name
            if (name === "home") refresh()
            return
        }
        if (["wifi","bluetooth","mixer"].includes(name)) {
            opening = true
            run(["open",name], (ok, data, reason) => {
                opening = false
                if (area === "hardware" && panel.item) panel.item.notice = ok ? "" : reason
                else error = ok ? "" : reason
                refresh()
            })
            return
        }
        // Like a direct launcher, each registered page has one owning editor.
        const args = ["open",name]
        if (key) args.push(key)
        if (option) args.push(option)
        Quickshell.execDetached(helper.concat(args))
        if (name !== "shortcuts") Qt.quit()
    }
    function back() {
        if (area === "home") {
            if (!homeView.resetSearch()) Qt.quit()
        } else if (cameFrom === "hardware") {
            navigate("hardware",device)
        } else navigate("home")
    }
    Component.onCompleted: {
        run(["home-data"], (ok, result) => {
            if (ok && result) catalog = result
            else error = "Couldn’t load the installed settings. Reopen Toggles to try again."
        })
        refresh()
    }
    Component {
        id: job
        Process {
            id: action
            required property var done
            stdout: StdioCollector {id: output}
            stderr: StdioCollector {id: warning}
            onExited: code => {
                let body = null
                if (code === 0 && output.text.trim()) {
                    try { body = JSON.parse(output.text) } catch (ignored) {}
                }
                done(code === 0, body, warning.text.trim().slice(-160) || "The desktop service didn’t answer.")
                destroy()
            }
        }
    }
    Window {
        id: win
        title: app.area === "hardware" ? "Hardware" : "Toggles"
        width: Math.min(1280, Screen.width)
        height: Math.min(760, Screen.height-32)
        minimumWidth: 616; minimumHeight: 600
        visible: true; color:"#08111e"
        onClosing: Qt.quit()
        onActiveChanged: if (active && app.catalog.groups) app.refresh()
        Shortcut { sequence:"Escape"; onActivated: {
            if (app.area === "hardware" && panel.item) panel.item.back()
            else app.back()
        } }
        Shortcut { sequence:"Alt+Left"; onActivated: app.back() }
        Home {
            id: homeView
            anchors.fill: parent; visible: app.area === "home"; focus: visible
            catalog: app.catalog; readings: app.readings; message: app.error; changing: app.changing
            onRefresh: { app.error = ""; app.refresh() }
            onNavigate: (id,key,option) => app.navigate(id,key,option)
            onChangeRadio: (id,want) => app.changeRadio(id,want)
        }
        Loader {
            id: panel
            anchors.fill: parent; active: app.area !== "home"; focus: active
            function loadPage() {
                if (app.area === "hardware") setSource("file://" + app.rootPath + "/hardware/ui/Hardware.qml",
                    {initialPage:app.device, reducedMotion:Qt.binding(() => app.catalog.less_motion !== false)})
                else if (app.area === "caps") setSource("file://" + app.rootPath + "/studio/ui/toggles/Caps.qml", {reducedMotion:Qt.binding(() => app.catalog.less_motion !== false)})
                else if (app.area === "afterglow") setSource("file://" + app.rootPath + "/studio/ui/toggles/Afterglow.qml",
                    {reducedMotion:Qt.binding(() => app.catalog.less_motion !== false), wallpaper:Qt.binding(() => app.catalog.wallpaper || "")})
                else if (app.area === "clock") setSource("file://" + app.rootPath + "/studio/ui/toggles/Clock.qml", {key:app.setting, reducedMotion:Qt.binding(() => app.catalog.less_motion !== false)})
                else if (app.area === "home-base") setSource("file://" + app.rootPath + "/studio/ui/toggles/HomeBase.qml",
                    {reducedMotion:Qt.binding(() => app.catalog.less_motion !== false), wallpaper:Qt.binding(() => app.catalog.wallpaper || "")})
                else if (["notifications","osd","launcher"].includes(app.area))
                    setSource("DesktopAlerts.qml", {section:app.area})
                else source = ""
            }
            Component.onCompleted: loadPage()
            onLoaded: item.forceActiveFocus()
        }
        Connections {
            target: app
            function onAreaChanged() { panel.loadPage() }
        }
        Connections {
            target: panel.item; ignoreUnknownSignals: true
            function onBackRequested() { app.back() }
            function onNavigateRequested(page, key) { app.navigate(page, key || "") }
            function onStudioRequested(area, option) { app.navigate("@studio",area,option) }
        }
        Column {
            visible: panel.active && panel.status === Loader.Error
            anchors.centerIn: parent; spacing:18
            Text { text:"This control couldn’t open."; font.family:"Inter"; font.pixelSize:19; color:"#ffe2be" }
            ControlButton { text:"Back to Toggles"; onClicked: app.navigate("home") }
        }
    }
}
