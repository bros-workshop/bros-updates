// Offscreen Qt fixture for the generated SDDM theme: mocks SDDM's context (config, userModel, sessionModel, sddm,
// keyboard, primaryScreen) with dummy data, drives a scenario and saves frames (OUT_PREFIX-<tag>.png). It also
// prints checkable facts ("fixture: fact KEY VALUE"). No SDDM, no compositor, no root.
// run via shoot.py (fills in theme.conf); qml6 wrapper.qml -- THEME_DIR OUT_PREFIX WxH SCENARIO [ICON]
//   form      the page waiting (empty field)             typed     7 characters typed
//   error     a wrong password (loginFailed)              timeout   no answer from SDDM (the watchdog)
//   caps      caps lock on                                multi     2 users, sessions Hyprland (uwsm-managed),
//   hyprland  only the two Hyprland sessions                        Hyprland, Plasma (Wayland); the chooser open
//   focus     Tab through every control (one frame each)  handover  keyframe -> page -> submit -> keyframe frames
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
    QtObject { id: keyboard; property bool capsLock: win.scenario === "caps"; property bool numLock: false }
    ListModel {
        id: userModel
        property int lastIndex: 0
        Component.onCompleted: {
            append({ name: "rider", realName: "Demo Rider", icon: win.icon, needsPassword: true })
            if (win.scenario === "multi" || win.scenario === "focus") append({ name: "guest", realName: "Guest Bro", icon: "", needsPassword: true })
        }
    }
    ListModel {
        id: sessionModel
        property int lastIndex: 0
        Component.onCompleted: {
            append({ name: "Hyprland (uwsm-managed)" })
            if (win.scenario === "multi" || win.scenario === "hyprland" || win.scenario === "focus") append({ name: "Hyprland" })
            if (win.scenario === "multi" || win.scenario === "focus") append({ name: "Plasma (Wayland)" })
        }
    }
    QtObject {
        id: sddm
        property bool canSuspend: true; property bool canReboot: true; property bool canPowerOff: true
        signal loginFailed(); signal loginSucceeded(); signal informationMessage(string message)
        function login(u, p, s) { console.log("fixture: login", u, "len", p.length, "session", s); if (win.scenario !== "timeout" && win.scenario !== "handover") failT.start() }
        function suspend() {} function reboot() {} function powerOff() {}
    }
    Timer {
        id: failT; interval: 400
        onTriggered: {
            if (win.scenario === "lockout") {
                sddm.informationMessage("The account is locked due to 6 failed logins.")
                sddm.informationMessage("(1 minute left to unlock)")
                sddm.informationMessage("Authentication failure")
            }
            sddm.loginFailed()
        }
    }

    Component.onCompleted: loader.source = "file://" + themeDir + "/Main.qml"
    Loader { id: loader; anchors.fill: parent; focus: true }

    function walk(it, f) { if (!it) return; f(it); for (var i = 0; i < it.children.length; i++) walk(it.children[i], f) }
    function findInput() { var r = null; walk(loader.item, function (it) { if (!r && it.echoMode !== undefined && it.echoMode === TextInput.Password) r = it }); return r }
    function findNamed(n) { var r = null; walk(loader.item, function (it) { if (!r && it.objectName === n) r = it }); return r }
    function shown(it) { for (var p = it; p; p = p.parent) { if (!p.visible || p.opacity <= 0.01) return false } return true }
    function facts() {
        var page = loader.item, field = page.field
        console.log("fixture: fact fieldBottom " + (field[1] + field[3]))
        console.log("fixture: fact fieldFits " + (field[1] + field[3] + page.u * 4 < page.height))
        var mark = win.findNamed("osMark")
        console.log("fixture: fact markFits " + (mark && page.kz && mark.y > page.my(page.kz.h - page.kz.bottom_band.side)
                                                  && mark.y + mark.height < page.height))
        var texts = []
        walk(loader.item, function (it) { if (it.text !== undefined && typeof it.text === "string" && it.text.length && it.echoMode === undefined && shown(it)) texts.push(it.text) })
        console.log("fixture: fact texts " + JSON.stringify(texts))
        var chip = findNamed("sessionChip")
        console.log("fixture: fact sessionChip " + (chip && shown(chip)))
        var f = win.activeFocusItem
        var name = ""
        for (var p = f; p && !name; p = p.parent) name = p.objectName || ""
        console.log("fixture: fact focus " + name)
    }
    function shot(tag) { var t = tag; win.contentItem.grabToImage(function (r) { r.saveToFile(win.outPrefix + "-" + t + ".png"); console.log("fixture: saved", t) }) }
    // the scenario's steps: [ms, action]
    readonly property var steps: ({
        "form": [[200, "shot keyframe"], [2200, "shot form"], [2300, "facts"]],
        "typed": [[200, "shot keyframe"], [2000, "type"], [3000, "shot typed"], [3100, "facts"]],
        "error": [[200, "shot keyframe"], [2000, "type"], [2600, "submit"], [4750, "shot error"], [4800, "facts"], [6400, "shot error-settled"]],
        "lockout": [[2000, "type"], [2600, "submit"], [4750, "shot lockout"], [4800, "facts"]],
        "timeout": [[200, "shot keyframe"], [2000, "type"], [2600, "submit"], [5800, "shot timeout"], [5900, "facts"]],
        "caps": [[200, "shot keyframe"], [2200, "shot caps"], [2300, "facts"]],
        "hyprland": [[2200, "shot form"], [2300, "facts"]],
        "multi": [[2200, "shot form"], [2300, "facts"], [2400, "menu"], [2800, "shot sessions"]],
        "focus": [[2200, "tab"], [2500, "shot focus-1"], [2550, "facts"], [2600, "tab"], [2900, "shot focus-2"], [2950, "facts"], [3000, "tab"], [3300, "shot focus-3"], [3350, "facts"],
                  [3400, "tab"], [3700, "shot focus-4"], [3750, "facts"], [3800, "tab"], [4100, "shot focus-5"], [4150, "facts"], [4200, "tab"], [4500, "shot focus-6"], [4550, "facts"],
                  [4600, "tab"], [4900, "shot focus-7"], [4950, "facts"], [5000, "tab"], [5300, "shot focus-8"], [5350, "facts"]],
        "handover": [[100, "shot h00-keyframe"], [600, "shot h01-rise"], [850, "shot h02-rise"], [1100, "shot h03-fade"], [2000, "shot h04-page"], [2050, "type"], [2600, "shot h05-typed"],
                     [2650, "submit"], [2850, "shot h06-sweep"], [3150, "shot h07-return"], [3500, "shot h08-keyframe"]]
    })[win.scenario] || [[2200, "shot form"]]
    property int idx: 0
    property int t: 0
    Timer {
        interval: 50; repeat: true; running: loader.status === Loader.Ready
        onTriggered: {
            win.t += 50
            while (win.idx < win.steps.length && win.steps[win.idx][0] <= win.t) {
                var a = win.steps[win.idx][1].split(" "), pw = win.findInput()
                if (a[0] === "shot") win.shot(a[1])
                else if (a[0] === "facts") win.facts()
                else if (a[0] === "type") pw.text = "demo123"
                else if (a[0] === "submit") pw.accepted()
                else if (a[0] === "menu") { var c = win.findNamed("sessionChip"); if (c) c.open() }
                else if (a[0] === "tab") { var n = win.activeFocusItem ? win.activeFocusItem.nextItemInFocusChain(true) : pw; if (n) n.forceActiveFocus() }
                win.idx++
            }
            if (win.idx >= win.steps.length && win.t > win.steps[win.steps.length - 1][0] + 400) Qt.quit()
        }
    }
}
