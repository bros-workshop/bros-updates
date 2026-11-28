// Offscreen Qt fixture for the generated SDDM theme: mocks SDDM's context (config, userModel, sessionModel,
// sddm, primaryScreen) with dummy data and saves timed frames. No SDDM, no compositor, no root.
// run via shoot.py (fills in theme.conf); qml6 wrapper.qml -- THEME_DIR OUT_PREFIX WxH SCENARIO [ICON]
//   SCENARIO: form (idle form), typed (7 chars), error (wrong password -> loginFailed),
//             multi (2 users; sessions Hyprland (uwsm-managed), Hyprland, Plasma; session menu open)
import QtQuick
import QtQuick.Window

Window {
    id: win
    readonly property var args: Qt.application.arguments.slice(Qt.application.arguments.indexOf("--") + 1)
    readonly property string themeDir: args[0]
    readonly property string outPrefix: args[1]
    readonly property var size: String(args[2] || "1280x800").split("x")
    readonly property string scenario: args[3] || "form"
    readonly property string icon: args[4] || ""
    width: Number(size[0]); height: Number(size[1]); visible: true; color: "black"

    QtObject { id: config; /*CONFIG*/ }   // theme.conf, filled in by shoot.py
    QtObject { id: primaryScreen }
    ListModel {
        id: userModel
        property int lastIndex: 0
        Component.onCompleted: {
            append({ name: "rider", realName: "Demo Rider", icon: win.icon, needsPassword: true })
            if (win.scenario === "multi") append({ name: "guest", realName: "Guest Bro", icon: "", needsPassword: true })
        }
    }
    ListModel {
        id: sessionModel
        property int lastIndex: 0
        Component.onCompleted: {
            append({ name: "Hyprland (uwsm-managed)" })
            if (win.scenario === "multi") { append({ name: "Hyprland" }); append({ name: "Plasma (Wayland)" }) }
        }
    }
    QtObject {
        id: sddm
        property bool canSuspend: true; property bool canReboot: true; property bool canPowerOff: true
        signal loginFailed(); signal loginSucceeded()
        function login(u, p, s) { console.log("fixture: login", u, "len", p.length, "session", s); failT.start() }
        function suspend() {} function reboot() {} function powerOff() {}
    }
    Timer { id: failT; interval: 400; onTriggered: sddm.loginFailed() }

    Component.onCompleted: loader.source = "file://" + themeDir + "/Main.qml"
    Loader { id: loader; anchors.fill: parent }

    function findInput(it) {
        if (!it) return null
        if (it.echoMode !== undefined && it.echoMode === TextInput.Password) return it
        for (var i = 0; i < it.children.length; i++) { var r = findInput(it.children[i]); if (r) return r }
        return null
    }
    function findNamed(it, n) {
        if (!it) return null
        if (it.objectName === n) return it
        for (var i = 0; i < it.children.length; i++) { var r = findNamed(it.children[i], n); if (r) return r }
        return null
    }
    function shot(tag) { win.contentItem.grabToImage(function (r) { r.saveToFile(win.outPrefix + "-" + tag + ".png"); console.log("fixture: saved", tag) }) }
    property int step: 0
    Timer {
        interval: 100; repeat: true; running: loader.status === Loader.Ready
        property int t: 0
        onTriggered: {
            t += 100
            var pw = win.findInput(loader.item)
            if (t === 200) win.shot("keyframe")
            if (t === 2000) { if (win.scenario !== "error") win.shot("form"); if (win.scenario !== "form" && win.scenario !== "multi") pw.text = "demo123" }
            if (t === 3000 && win.scenario === "typed") win.shot("typed")
            if (t === 3000 && win.scenario === "error") pw.accepted()
            if (t === 4600 && win.scenario === "error") win.shot("error")
            if (t === 2600 && win.scenario === "multi") { var m = win.findNamed(loader.item, "sessionMenu"); if (m) m.visible = true }
            if (t === 3000 && win.scenario === "multi") win.shot("sessions")
            if (t === 5000) Qt.quit()
        }
    }
}
