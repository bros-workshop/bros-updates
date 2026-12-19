// BrOS "Drop In" SDDM greeter (part of HyprBro, the BrOS desktop layer) (SDDM theme API 2.0, Qt 6, QtQuick only). MIT license.
//
// The lock screen's sibling ("Twin"): the same scene, scanline bands, neon clock and neon field, taken from the
// greeter kit Bouncer exports (bouncer/KIT.md; gen_greeter.py draws an equivalent one when Bouncer is absent),
// with the user's ring at the center of the scene's ring and a dial around it that carries state.
//
// The first frame is the boot chain's shared keyframe: the lit rainbow ring at the center of the screen with
// its bloom and the BrOS wordmark, exactly where Plymouth left it. The ring then glides into place as the
// avatar frame and the page fades in around it. Submitting reverses that (the dial sweeps, the page fades,
// the ring returns to the keyframe) and only then calls sddm.login(), so the desktop entrance starts from the
// same frame. Ambient motion (the bloom's breath, the dial's glint, the caret) rests after a minute without
// input; with motion off the page is complete as a still.
import QtQuick
import QtQuick.Effects
import QtQuick.Window

Rectangle {
    id: root
    width: 1920; height: 1080
    color: cfg("bg", "#0b0d12")

    // ---------------------------------------------------------------- config
    function cfg(key, fallback) {
        var v = (typeof config !== "undefined" && config[key] !== undefined && config[key] !== "") ? config[key] : fallback
        return v
    }
    function num(key, fallback) { var v = Number(cfg(key, fallback)); return isNaN(v) ? fallback : v }
    readonly property bool isPrimary: cfg("form_on_every_screen", "false") === "true" || (typeof primaryScreen === "undefined") || primaryScreen
    readonly property real dpr: Screen.devicePixelRatio > 0 ? Screen.devicePixelRatio : 1
    readonly property real ss: Math.min(width, height)
    readonly property real refs: num("ref_S", 1080)
    readonly property real assetScale: ss / refs
    readonly property real ringR: num("ring_r", 0.10) * ss
    readonly property real keyBloom: num("key_bloom", 0.35)
    readonly property color fg: cfg("fg", "#e8ecf4")
    readonly property color muted: cfg("muted", "#8b93a7")
    readonly property color surface: cfg("surface", "#161a22")
    readonly property color accent: cfg("accent", "#38d9de")
    readonly property color accent2: cfg("accent2", "#b669ff")
    readonly property color warn: cfg("warn", "#ffdf44")
    readonly property color bad: cfg("bad", "#ff4545")
    readonly property var rainbow: String(cfg("rainbow", "#ff4545,#ff922b,#ffdf44,#45da72,#38d9de,#5185ff,#b669ff")).split(",")
    readonly property int nStops: num("n_stops", rainbow.length)

    // ---------------------------------------------------------------- the kit: pick the size, map its pixels
    Kit { id: kit }
    readonly property string fontUi: kit.fontUi.length ? kit.fontUi : cfg("font", "Inter")
    readonly property bool upperLabels: kit.labelCase !== "as-written"
    readonly property var kz: pickKit(Math.round(width * dpr), Math.round(height * dpr))
    function pickKit(pw, ph) {
        var list = kit.sizes, best = null, bs = 1e9
        for (var i = 0; list && i < list.length; i++) {
            var e = list[i]
            var s = (e.w === pw && e.h === ph) ? Math.abs(e.scale - dpr) * 0.01
                    : 10 + Math.abs(Math.log((e.w / e.h) / (pw / ph))) * 100 + Math.abs(Math.log(e.w / pw))
            if (s < bs) { bs = s; best = e }
        }
        return best
    }
    // A boot display can be wider than the installed kit. Keep the full height
    // of both bands and the password field. Only the plate stretches sideways.
    readonly property real kk: kz ? height / kz.h : 1
    readonly property real kx: kz ? Math.max(width / kz.w, kk) : 1
    readonly property real kox: kz ? (width - kz.w * kx) / 2 : 0
    function mx(x) { return kox + x * kx }
    function my(y) { return y * kk }
    function ml(v) { return v * kk }
    readonly property real u: kz ? kz.unit * kk : ss / 720                 // Bouncer's UI unit, in logical px
    readonly property real labelPx: Math.max(13, u * 11)                // labels: never below 13 px
    readonly property real focusX: kz ? mx(kz.focus[0]) : width / 2
    readonly property real focusY: kz ? my(kz.focus[1]) : height * 0.47
    readonly property real avatarR: ss * 0.085
    readonly property real formRingScale: avatarR / ringR
    readonly property real dialIn: avatarR * 1.20
    readonly property real dialOut: avatarR * 1.38
    readonly property var field: kz ? [mx(kz.field[0]), my(kz.field[1]), kz.field[2] * kx, ml(kz.field[3])] : [width * 0.3, height * 0.88, width * 0.4, ss * 0.05]

    // ---------------------------------------------------------------- state
    property string phase: "boot"            // boot -> form -> leaving (-> form on failure)
    property int userIndex: Math.max(0, userModel.lastIndex)
    property int sessionIndex: Math.max(0, sessionModel.lastIndex)
    property bool ambient: cfg("ambient", "true") === "true"
    property bool awake: true
    property string errorText: ""
    property var lockoutDeadline: 0
    property double lockoutClock: Math.floor(Date.now() / 1000)
    readonly property int lockoutSeconds: lockoutDeadline === -1 ? -1
                                              : Math.max(0, lockoutDeadline - lockoutClock)
    readonly property bool lockedOut: lockoutSeconds !== 0
    onLockedOutChanged: {
        pw.clear()
        root.errorText = ""
        if (!lockedOut)
            Qt.callLater(function () {
                if (!root.lockedOut && root.isPrimary && root.phase === "form")
                    pw.forceActiveFocus()
            })
        root.poke()
    }

    function refreshLockout() {
        root.lockoutClock = Math.floor(Date.now() / 1000)
        if (root.isPrimary && root.userName && typeof sddm.checkLockout === "function")
            sddm.checkLockout(root.userName)
    }

    Timer {
        interval: 1000
        running: root.isPrimary
        repeat: true
        onTriggered: root.refreshLockout()
    }
    property var pamMessages: []
    Timer { id: idle; interval: 60000; running: root.ambient; onTriggered: root.awake = false }
    function poke() { root.awake = root.ambient; if (root.ambient) idle.restart() }

    // ---------------------------------------------------------------- password gem state (bouncer/src/gems.h)
    readonly property real gemStep: kz ? kz.gems.step * kx : ss * 0.026
    readonly property real gemScale: kz ? ml(kz.gems.radius) / num("gem_r", 10) : assetScale
    property real now: 0
    property real animUntil: 0
    property real fuseT0: 0
    property int keyCount: 0
    property int prevLen: 0
    ListModel { id: gemModel }     // {color, born}
    ListModel { id: ghostModel }   // {slot, color, fx (1 burn, 2 scatter), t0, seed}
    function wall() { return Date.now() / 1000 }
    function gemSpring(t) {
        if (t <= 0) return 0
        var w = 30, z = 0.42, wd = w * Math.sqrt(1 - z * z)
        return 1 - Math.exp(-z * w * t) * (Math.cos(wd * t) + z / Math.sqrt(1 - z * z) * Math.sin(wd * t))
    }
    function smoothstep(a, b, x) { var t = Math.max(0, Math.min(1, (x - a) / (b - a))); return t * t * (3 - 2 * t) }
    function hash(x) { var v = Math.sin(x * 91.17 + 3.1) * 43758.5453; return v - Math.floor(v) }
    function gemX0() { return kz ? mx(kz.gems.x0) - root.field[0] : root.field[3] * 0.8 }
    function gemSlots() { return Math.max(1, Math.floor((root.field[2] - gemX0() - root.field[3] * 0.6) / gemStep) + 1) }
    function kick(until) { now = wall(); animUntil = Math.max(animUntil, now + until) }
    function onPwChanged(len) {
        var t = wall(), slots = gemSlots(), i
        if (len > prevLen) {
            for (i = prevLen; i < len; i++) {
                var color = keyCount % nStops
                keyCount++
                if (i < slots && gemModel.count < slots) gemModel.append({ "color": color, "born": t })
            }
            kick(0.9)
        } else if (len < prevLen) {
            if (len === 0 && prevLen > 1) {
                for (i = 0; i < gemModel.count; i++)
                    ghostModel.append({ "slot": i, "color": gemModel.get(i).color, "fx": 2, "t0": t, "seed": Math.random() })
                gemModel.clear()
            } else {
                for (i = prevLen; i > len; i--) {
                    if (i - 1 >= slots || gemModel.count === 0) continue
                    var last = gemModel.count - 1
                    ghostModel.append({ "slot": last, "color": gemModel.get(last).color, "fx": 1, "t0": t, "seed": Math.random() })
                    gemModel.remove(last)
                }
            }
            kick(0.45)
        }
        prevLen = len
    }
    FrameAnimation {
        running: root.animUntil > root.now
        onTriggered: {
            root.now = root.wall()
            for (var i = ghostModel.count - 1; i >= 0; i--) {
                var g = ghostModel.get(i)
                if (root.now - g.t0 > (g.fx === 1 ? 0.38 : 0.42)) ghostModel.remove(i)
            }
        }
    }

    // keyboard-first: any printable key typed while a control has focus goes to the password
    function typeThrough(e) {
        if (root.phase !== "form" || root.lockedOut || !e.text || e.text.length !== 1 || e.text.charCodeAt(0) < 32 || (e.modifiers & (Qt.ControlModifier | Qt.AltModifier | Qt.MetaModifier))) return
        pw.forceActiveFocus(); pw.insert(pw.cursorPosition, e.text); e.accepted = true
    }

    // ---------------------------------------------------------------- users / sessions
    Repeater { id: users; model: userModel; delegate: Item {
        property string uName: model.name; property string uReal: model.realName || ""
        property string uIcon: model.icon || "" } }
    Repeater { id: sessions; model: sessionModel; delegate: Item { property string sName: model.name || "" }
        onItemAdded: root.refreshChoices(); onItemRemoved: root.refreshChoices() }
    readonly property var curUser: users.count > 0 ? users.itemAt(Math.min(userIndex, users.count - 1)) : null
    readonly property string userName: curUser ? curUser.uName : ""
    onUserNameChanged: {
        root.lockoutDeadline = 0
        root.refreshLockout()
    }
    readonly property string displayName: curUser ? (curUser.uReal.length ? curUser.uReal : curUser.uName) : ""
    function isStockFace(p) { p = String(p || ""); return p === "" || /\/sddm\/faces\/(\.face\.icon|[^/]*default[^/]*)$/.test(p) }
    readonly property bool hasPhoto: curUser !== null && !isStockFace(curUser.uIcon)
    function nextUser(d) { if (users.count < 2) return; root.userIndex = (root.userIndex + d + users.count) % users.count; pw.text = ""; root.errorText = ""; root.poke() }
    // the real choices: every Hyprland session is BrOS (the uwsm-managed one preferred); a parenthesized variant
    // that only names the session manager is dropped, so the same desktop never shows up twice and the word
    // never shows at all
    property var choices: []
    function cleanTitle(n) {
        n = String(n)
        if (/^Hyprland\b/i.test(n)) return "BrOS"
        return n.replace(/\s*\([^)]*uwsm[^)]*\)\s*/ig, " ").replace(/\buwsm\b/ig, "").replace(/\s+/g, " ").trim()
    }
    function refreshChoices() {
        var out = [], at = {}, last = Math.max(0, sessionModel.lastIndex)
        for (var i = 0; i < sessions.count; i++) {
            var it = sessions.itemAt(i)
            if (!it) continue
            var t = cleanTitle(it.sName)
            if (at[t] === undefined) { at[t] = out.length; out.push({ "title": t, "index": i }); continue }
            var c = out[at[t]]   // the same desktop twice: keep the one used last, else the uwsm-managed one
            if (i === last || (c.index !== last && /uwsm/i.test(it.sName))) c.index = i
        }
        out.sort(function (a, b) { return (a.title === "BrOS" ? 0 : 1) - (b.title === "BrOS" ? 0 : 1) })
        root.choices = out
        var cur = sessions.itemAt(root.sessionIndex)
        if (!cur || at[cleanTitle(cur.sName)] === undefined) root.sessionIndex = out.length ? out[0].index : 0
        else if (cleanTitle(cur.sName) === "BrOS") root.sessionIndex = out[0].title === "BrOS" ? out[0].index : root.sessionIndex
    }
    readonly property int choiceNow: { for (var k = 0; k < choices.length; k++) if (cleanTitle(sessions.itemAt(sessionIndex) ? sessions.itemAt(sessionIndex).sName : "") === choices[k].title) return k; return 0 }

    // ---------------------------------------------------------------- the plate (scene + bands + field), hidden in the keyframe
    Image {
        id: plate
        source: root.kz ? root.kz.plate : ""
        visible: status === Image.Ready
        x: root.kox
        width: root.kz ? root.kz.w * root.kx : root.width; height: root.height
        smooth: true; asynchronous: false; cache: false
        opacity: 0
    }

    // ---------------------------------------------------------------- the ring (keyframe at start) + the dial
    Item {
        id: stage
        anchors.fill: parent
        property real ringY: root.height / 2
        property real ringScale: 1
        readonly property real ringX: root.width / 2
        Image {
            id: bloom
            source: "assets/bloom.png"
            smooth: true
            width: sourceSize.width * 2 * root.assetScale * stage.ringScale; height: width
            x: stage.ringX - width / 2; y: stage.ringY - height / 2
            opacity: root.keyBloom
            SequentialAnimation on opacity {   // the bloom breathes while the page waits
                running: root.phase === "form" && root.awake
                loops: Animation.Infinite
                NumberAnimation { to: root.keyBloom + 0.14; duration: 2600; easing.type: Easing.InOutSine }
                NumberAnimation { to: root.keyBloom - 0.05; duration: 2600; easing.type: Easing.InOutSine }
            }
        }
        Image {   // the BrOS wordmark: part of the keyframe; it hands over to the avatar and comes back on submit
            id: brand
            source: "assets/wordmark.png"
            smooth: true
            width: sourceSize.width * root.assetScale * stage.ringScale; height: sourceSize.height * root.assetScale * stage.ringScale
            x: stage.ringX - width / 2; y: stage.ringY - height / 2
            opacity: 1
        }
        Item {
            id: avatar
            width: (root.ringR - root.ss * 0.016) * 2 * stage.ringScale; height: width
            x: stage.ringX - width / 2; y: stage.ringY - height / 2
            opacity: 0
            Rectangle { anchors.fill: parent; radius: width / 2; color: Qt.rgba(0.01, 0.012, 0.02, 0.92) }
            Image { id: face; anchors.fill: parent; source: root.hasPhoto ? root.curUser.uIcon : ""; fillMode: Image.PreserveAspectCrop; visible: false; smooth: true }
            Item { id: faceMask; anchors.fill: parent; visible: false; layer.enabled: true
                Rectangle { anchors.fill: parent; radius: width / 2; color: "black" } }
            MultiEffect { anchors.fill: parent; source: face; visible: face.status === Image.Ready; maskEnabled: true; maskSource: faceMask }
            Text {
                anchors.centerIn: parent
                visible: face.status !== Image.Ready
                text: root.displayName.length ? root.displayName.charAt(0).toUpperCase() : "?"
                color: "white"
                font.family: root.fontUi
                font.pixelSize: parent.height * 0.48
                font.weight: Font.DemiBold
                style: Text.Outline; styleColor: Qt.rgba(root.accent.r, root.accent.g, root.accent.b, 0.35)
            }
        }
        Image {
            id: ring
            source: "assets/ring.png"
            smooth: true
            width: sourceSize.width * root.assetScale * stage.ringScale; height: width
            x: stage.ringX - width / 2; y: stage.ringY - height / 2
        }
        // the dial: 60 ticks around the avatar ring (Peace Out's dial). Still: dim ticks. Awake: a glint walks
        // round. Submit: the accent sweeps the full circle. A miss: the deck's red, fading back.
        Item {
            id: dial
            visible: root.isPrimary
            x: stage.ringX; y: stage.ringY
            opacity: ui.opacity
            property real sweep: 0
            property real alarm: 0
            property real glint: 0
            readonly property real k: stage.ringScale / root.formRingScale
            NumberAnimation on glint { from: 0; to: 60; duration: 9000; loops: Animation.Infinite; running: root.phase === "form" && root.awake }
            Repeater {
                model: 60
                Item {
                    rotation: index * 6
                    readonly property real gd: Math.min(Math.abs(index - dial.glint), 60 - Math.abs(index - dial.glint))
                    readonly property real lit: index / 60 < dial.sweep ? 1 : 0
                    readonly property real shine: root.awake && root.phase === "form" ? Math.exp(-gd * gd / 5) : 0
                    Rectangle {
                        readonly property real len: (root.dialOut - root.dialIn) * (index % 5 === 0 ? 1.0 : 0.62)
                        width: Math.max(1.5, root.u * 1.5); height: len * dial.k
                        x: -width / 2; y: -root.dialIn * dial.k - height
                        radius: width / 2
                        color: dial.alarm > 0.02 ? Qt.rgba(root.bad.r * dial.alarm + root.accent.r * (1 - dial.alarm), root.bad.g * dial.alarm + root.accent.g * (1 - dial.alarm), root.bad.b * dial.alarm + root.accent.b * (1 - dial.alarm), 1)
                               : (parent.lit > 0 ? Qt.lighter(root.accent, 1.25) : root.accent)
                        opacity: Math.min(1, (index % 5 === 0 ? 0.42 : 0.24) + 0.6 * parent.shine + 0.76 * parent.lit + 0.7 * dial.alarm)
                    }
                }
            }
        }
    }

    // "auto" follows the computer's region, like the lock screen. Qt needs AM/PM in the format to count to 12.
    function clockText(d) {
        var f = cfg("clock_format", "auto")
        if (f !== "auto") return Qt.formatTime(d, f)
        return /ap/i.test(Qt.locale().timeFormat(Locale.ShortFormat)) ? Qt.formatTime(d, "h:mm ap").replace(/[^0-9:]/g, "")
                                                                      : Qt.formatTime(d, "HH:mm")
    }

    // ---------------------------------------------------------------- the page (primary screen only)
    Item {
        id: ui
        anchors.fill: parent
        visible: root.isPrimary
        opacity: 0

        // the neon clock: Bouncer's glyphs, one pre-colored set per slot (the glow walks the deck rainbow)
        Item {
            id: clock
            visible: root.kz !== null
            property string t: root.clockText(new Date())
            readonly property var g: root.kz ? root.kz.glyphs : null
            function adv(c) { return g && g.chars[c] ? g.chars[c].adv : 0 }
            readonly property real total: { var s = 0; for (var i = 0; i < t.length; i++) s += adv(t.charAt(i)); return s }
            readonly property var box: root.kz ? root.kz.clock : [0, 0, 0, 0]
            function gx(i) { var x = box[0] + box[2] / 2 - total / 2; for (var j = 0; j < i; j++) x += adv(t.charAt(j)); return x }
            Accessible.role: Accessible.StaticText
            Accessible.name: t
            Repeater {
                model: clock.g ? clock.t.length : 0
                Image {
                    readonly property string ch: clock.t.charAt(index)
                    readonly property var m: clock.g.chars[ch] || clock.g.chars["0"]
                    source: root.kz ? root.kz.slots[Math.min(index, 4)] : ""
                    sourceClipRect: Qt.rect(m.x, 0, m.w, clock.g.cellH)
                    x: root.kz ? root.width / 2 + root.ml(clock.gx(index) - clock.g.pad - root.kz.w / 2) : 0
                    y: root.my(clock.box[1] + clock.box[3] / 2 - clock.g.cellH / 2)
                    width: root.ml(m.w); height: root.ml(clock.g.cellH)
                    smooth: true
                }
            }
        }
        Text {
            id: date
            anchors.horizontalCenter: parent.horizontalCenter
            y: root.kz ? root.my(root.kz.date[1] + root.kz.date[3] / 2) - height / 2 : root.height * 0.2
            color: Qt.rgba(root.fg.r, root.fg.g, root.fg.b, 0.9)
            font.family: root.fontUi
            font.pixelSize: root.labelPx
            font.weight: Font.Medium
            font.letterSpacing: root.labelPx * 0.24
            font.capitalization: root.upperLabels ? Font.AllUppercase : Font.MixedCase
            text: Qt.formatDate(new Date(), cfg("date_format", "dddd  ·  MMMM d"))
        }
        Timer {
            interval: 1000; repeat: true; running: root.phase !== "leaving"
            onTriggered: { var d = new Date(); clock.t = root.clockText(d); date.text = Qt.formatDate(d, cfg("date_format", "dddd  ·  MMMM d")) }
        }

        // the nameplate under the dial; with several users, chevrons either side (Left/Right on the plate too)
        Item {
            id: nameRow
            readonly property real h: Math.max(root.labelPx * 2.1, root.u * 22)
            x: 0; width: root.width; height: h
            y: root.focusY + root.dialOut + root.u * 10
            Glass {
                id: plateName
                anchors.horizontalCenter: parent.horizontalCenter
                width: nameText.implicitWidth + nameRow.h * 1.4; height: nameRow.h
                cut: height * 0.3
                edge: Qt.rgba(root.accent.r, root.accent.g, root.accent.b, 0.55)
                glow: 0.6
                focused: activeFocus
                activeFocusOnTab: users.count > 1
                objectName: "userPlate"
                Accessible.role: users.count > 1 ? Accessible.Button : Accessible.StaticText
                Accessible.name: users.count > 1 ? "User " + root.displayName + ", Left and Right switch users" : "User " + root.displayName
                Keys.onLeftPressed: root.nextUser(-1)
                Keys.onRightPressed: root.nextUser(1)
                Keys.onReturnPressed: pw.forceActiveFocus()
                Keys.onPressed: function (e) { root.typeThrough(e) }
                Text {
                    id: nameText
                    anchors.centerIn: parent
                    text: root.displayName
                    color: root.fg
                    font.family: root.fontUi
                    font.pixelSize: Math.max(15, root.u * 13)
                    font.weight: Font.DemiBold
                }
                MouseArea { anchors.fill: parent; enabled: users.count > 1; cursorShape: Qt.PointingHandCursor; onClicked: root.nextUser(1) }
            }
            Repeater {
                model: users.count > 1 ? 2 : 0
                Glass {
                    readonly property int dir: index === 0 ? -1 : 1
                    width: nameRow.h; height: nameRow.h
                    x: dir < 0 ? plateName.x - width - root.u * 6 : plateName.x + plateName.width + root.u * 6
                    cut: height * 0.3
                    edge: Qt.rgba(root.accent.r, root.accent.g, root.accent.b, 0.45)
                    focused: activeFocus
                    activeFocusOnTab: true
                    objectName: dir < 0 ? "userPrev" : "userNext"
                    Accessible.role: Accessible.Button
                    Accessible.name: dir < 0 ? "Previous user" : "Next user"
                    Keys.onReturnPressed: root.nextUser(dir)
                    Keys.onSpacePressed: root.nextUser(dir)
                    Keys.onPressed: function (e) { root.typeThrough(e) }
                    Text { anchors.centerIn: parent; text: parent.dir < 0 ? "‹" : "›"; color: root.fg; font.pixelSize: nameRow.h * 0.7; font.family: root.fontUi }
                    MouseArea { anchors.fill: parent; cursorShape: Qt.PointingHandCursor; onClicked: root.nextUser(parent.dir) }
                }
            }
        }

        // the password field: the plate draws the neon field; here the words, the gems, the caret and focus
        Item {
            id: capsule
            readonly property real labelSize: Math.max(13, height * 0.27)
            x: root.field[0]; y: root.field[1]; width: root.field[2]; height: root.field[3]
            property real shake: 0
            transform: Translate { x: capsule.shake }
            Glass {
                anchors.fill: parent
                anchors.margins: -Math.max(4, root.u * 4)
                visible: root.lockedOut
                cut: height * 0.32
                fill: root.surface
                edge: Qt.lighter(root.bad, 1.55)
                edgeWidth: Math.max(1.5, root.u * 1.2)
                glow: 0
            }
            Glass {   // keyboard focus on the field: a lit edge just outside the plate's rainbow one
                anchors.fill: parent
                anchors.margins: -Math.max(3, root.u * 3)
                visible: pw.activeFocus && !root.lockedOut
                cut: height * 0.36
                fill: "transparent"
                edge: root.accent
                edgeWidth: Math.max(1.5, root.u * 1.2)
                focused: true
                opacity: 0.55
            }
            TextInput {
                id: pw
                anchors.fill: parent
                echoMode: TextInput.Password
                color: "transparent"; selectionColor: "transparent"; selectedTextColor: "transparent"
                cursorVisible: false
                cursorDelegate: Item {}
                font.pixelSize: parent.height * 0.4
                verticalAlignment: TextInput.AlignVCenter
                focus: true
                activeFocusOnTab: true
                enabled: root.phase === "form" && !root.lockedOut
                objectName: "password"
                Accessible.role: Accessible.EditableText
                Accessible.passwordEdit: true
                Accessible.name: "Password for " + root.displayName
                Accessible.description: root.errorText
                onTextChanged: { root.errorText = ""; root.poke(); root.onPwChanged(text.length) }
                onAccepted: root.submit()
                Keys.onEscapePressed: text = ""
                Keys.onPressed: function (e) { root.poke() }
            }
            Text {
                anchors.centerIn: parent
                visible: pw.text.length === 0 && !root.lockedOut
                text: cfg("placeholder", "let yourself in")
                color: Qt.rgba(root.fg.r, root.fg.g, root.fg.b, pw.activeFocus ? 0.82 : 0.6)
                font.family: root.fontUi
                font.pixelSize: capsule.labelSize
                font.weight: Font.Medium
                font.letterSpacing: capsule.labelSize * 0.24
                font.capitalization: root.upperLabels ? Font.AllUppercase : Font.MixedCase
            }
            Text {
                anchors.centerIn: parent
                width: Math.max(0, capsule.width - capsule.height * 0.9)
                visible: root.lockedOut
                text: root.lockedOut ? sddm.lockoutMessage(root.lockoutSeconds) : ""
                textFormat: Text.PlainText
                horizontalAlignment: Text.AlignHCenter
                verticalAlignment: Text.AlignVCenter
                wrapMode: Text.Wrap
                font.family: root.fontUi
                font.pixelSize: capsule.labelSize
                font.weight: Font.DemiBold
                color: root.fg
                Accessible.role: Accessible.StaticText
            }
            Item {
                id: gemRow
                anchors.fill: parent
                readonly property real x0: root.gemX0()
                readonly property real cy: capsule.height / 2
                Repeater {
                    model: gemModel
                    Item {
                        id: gem
                        readonly property real t: root.now - model.born
                        readonly property real s: root.gemSpring(t)
                        readonly property real fk: root.fuseT0 > 0 ? Math.max(0, Math.min(1, ((root.now - root.fuseT0) / 0.30 - index / Math.max(1, gemModel.count) * 0.5) / 0.5)) : 0
                        x: gemRow.x0 + index * root.gemStep
                        y: gemRow.cy
                        Item {
                            width: 1; height: 1
                            transform: Scale { xScale: gem.s * (1 + 1.7 * gem.fk); yScale: gem.s * Math.max(1 - 0.92 * gem.fk, 0.05) }
                            opacity: 1 - root.smoothstep(0.6, 1, gem.fk)
                            Image {
                                source: "assets/gemglow_" + model.color + ".png"
                                width: sourceSize.width / 2 * root.gemScale; height: width
                                x: -width / 2; y: -height / 2
                                opacity: Math.min(1, 0.22 + 0.85 * Math.exp(-gem.t / 0.30)) * (1 - gem.fk)
                            }
                            Image {
                                source: "assets/gem_" + model.color + ".png"
                                width: sourceSize.width / 2 * root.gemScale; height: width
                                x: -width / 2; y: -height / 2
                            }
                            Image {
                                source: "assets/gem_flash.png"
                                width: sourceSize.width / 2 * root.gemScale; height: width
                                x: -width / 2; y: -height / 2
                                opacity: Math.max(Math.exp(-gem.t / 0.07), Math.min(1, gem.fk * 2.2))
                            }
                        }
                    }
                }
                Repeater {
                    model: ghostModel
                    Item {
                        id: ghost
                        readonly property real len: model.fx === 1 ? 0.38 : 0.42
                        readonly property real k: Math.max(0, Math.min(1, (root.now - model.t0) / len))
                        property real seedv: model.seed
                        property int fxv: model.fx
                        property int colorv: model.color
                        x: gemRow.x0 + model.slot * root.gemStep
                        y: gemRow.cy
                        Image {
                            visible: model.fx === 1
                            source: "assets/gem_ember.png"
                            width: sourceSize.width / 2 * root.gemScale * (0.7 + 1.4 * ghost.k); height: width
                            x: -width / 2; y: -height / 2
                            opacity: (1 - ghost.k) * 0.95
                        }
                        Repeater {
                            model: 6
                            Image {
                                readonly property real ac: (index + 0.5) * Math.PI / 3 - Math.PI
                                readonly property real sp: (ghost.fxv === 2 ? 3.4 : 1.7) * (0.7 + 0.6 * root.hash(ghost.seedv * 13 + index))
                                readonly property real ang: (root.hash(ghost.seedv * 7 + index) - 0.5) * (ghost.fxv === 2 ? 8 : 4.5) * ghost.k
                                readonly property real gr: root.kz ? root.ml(root.kz.gems.radius) : 10
                                source: "assets/shard_" + ghost.colorv + "_" + index + ".png"
                                width: sourceSize.width / 2 * root.gemScale; height: width
                                x: -width / 2 + Math.cos(ac) * sp * ghost.k * gr
                                y: -height / 2 + (Math.sin(ac) * sp * ghost.k + (ghost.fxv === 1 ? -ghost.k * ghost.k : 1.6 * ghost.k * ghost.k)) * gr
                                rotation: ang * 180 / Math.PI
                                scale: 1 - 0.35 * ghost.k
                                opacity: 1 - root.smoothstep(0.4, 1, ghost.k)
                            }
                        }
                    }
                }
                Rectangle {   // the caret: after the last gem, breathing while the page is awake (solid when still)
                    id: caret
                    visible: pw.activeFocus && root.phase === "form" && pw.text.length > 0
                    width: Math.max(2, root.u * 1.4); height: capsule.height * 0.42
                    radius: width / 2
                    x: gemRow.x0 + gemModel.count * root.gemStep - root.gemStep * 0.45 - width / 2
                    y: gemRow.cy - height / 2
                    color: Qt.lighter(root.accent, 1.4)
                    opacity: 0.95
                    SequentialAnimation on opacity {
                        running: caret.visible && root.awake
                        loops: Animation.Infinite
                        onRunningChanged: if (!running) caret.opacity = 0.95
                        NumberAnimation { to: 0.25; duration: 650; easing.type: Easing.InOutSine }
                        NumberAnimation { to: 0.95; duration: 650; easing.type: Easing.InOutSine }
                    }
                }
                Rectangle {   // the fuse: a sweep of light across the row on submit
                    visible: root.fuseT0 > 0 && root.now - root.fuseT0 < 0.35
                    readonly property real k: Math.min(1, (root.now - root.fuseT0) / 0.30)
                    height: (root.kz ? root.ml(root.kz.gems.radius) : 10) * 1.8; width: height * 3.8
                    y: gemRow.cy - height / 2
                    x: gemRow.x0 - width / 2 + k * Math.max(1, gemModel.count) * root.gemStep
                    radius: height / 2
                    opacity: Math.sin(Math.PI * k) * 0.9
                    gradient: Gradient {
                        orientation: Gradient.Horizontal
                        GradientStop { position: 0.0; color: "transparent" }
                        GradientStop { position: 0.5; color: "white" }
                        GradientStop { position: 1.0; color: "transparent" }
                    }
                }
            }
            SequentialAnimation {
                id: shakeAnim
                NumberAnimation { target: capsule; property: "shake"; to: -root.ss * 0.012; duration: 50 }
                NumberAnimation { target: capsule; property: "shake"; to: root.ss * 0.010; duration: 70 }
                NumberAnimation { target: capsule; property: "shake"; to: -root.ss * 0.006; duration: 70 }
                NumberAnimation { target: capsule; property: "shake"; to: 0; duration: 60 }
            }
        }

        // the house tag above the field: a wrong password, no answer from SDDM (the words: README "Boot chain copy")
        Glass {
            id: tag
            visible: root.errorText.length > 0 && !root.lockedOut
            objectName: "messageTag"
            readonly property real cy: root.kz ? root.my(root.kz.message[1] + root.kz.message[3] / 2) : capsule.y - root.u * 20
            width: Math.min(root.width * 0.9, tagText.implicitWidth + root.labelPx * 2.0)
            height: Math.max(tagText.contentHeight + root.labelPx, root.kz ? root.ml(root.kz.message[3]) * 0.85 : 30)
            x: root.width / 2 - width / 2 + capsule.shake
            y: cy - height / 2
            cut: height * 0.28
            edge: root.bad
            glow: 0.9
            Text {
                id: tagText
                anchors.centerIn: parent
                text: root.errorText
                textFormat: Text.PlainText
                width: Math.min(implicitWidth, root.width * 0.9 - root.labelPx * 2.0)
                horizontalAlignment: Text.AlignHCenter
                wrapMode: Text.WordWrap
                maximumLineCount: 3
                elide: Text.ElideRight
                color: root.fg
                font.family: root.fontUi
                font.pixelSize: root.labelPx
                font.weight: Font.Medium
            }
        }
        // caps lock, under the field (README copy)
        Text {
            objectName: "capsLine"
            anchors.horizontalCenter: parent.horizontalCenter
            y: root.kz ? Math.min(root.my(root.kz.hint[1] + root.kz.hint[3] / 2) - height / 2, root.height - height - 2) : capsule.y + capsule.height + 8
            visible: typeof keyboard !== "undefined" && keyboard && keyboard.capsLock === true
            text: "caps lock is on"
            color: Qt.lighter(root.accent, 1.15)
            font.family: root.fontUi
            font.pixelSize: root.labelPx
            font.weight: Font.DemiBold
            font.letterSpacing: root.labelPx * 0.12
        }

        // the bottom band's shoulders: BrOS (or the session chooser) on the left, power on the right
        Item {
            id: shoulders
            readonly property real side: root.kz ? root.ml(root.kz.bottom_band.side) : root.u * 82
            readonly property real bandTop: root.height - side
            readonly property real tabX0: root.kz ? root.mx(root.kz.bottom_band.x0) : root.width * 0.25
            readonly property real tabX1: root.kz ? root.mx(root.kz.bottom_band.x1) : root.width * 0.75
            readonly property real hexR: side * 0.28
            readonly property real margin: root.u * 22
            anchors.fill: parent

            Image {   // one session: just the name of the OS, quietly
                id: osMark
                objectName: "osMark"
                visible: root.choices.length < 2
                source: "assets/wordmark.png"
                smooth: true
                height: root.labelPx * 2.2; width: sourceSize.width * height / Math.max(1, sourceSize.height)
                x: shoulders.margin; y: shoulders.bandTop + shoulders.side * 0.48 - height / 2
                opacity: 0.8
                Accessible.role: Accessible.StaticText
                Accessible.name: "BrOS"
            }
            Glass {   // more than one real choice: the chooser
                id: sessionChip
                visible: root.choices.length > 1
                objectName: "sessionChip"
                height: Math.max(root.labelPx * 2.3, root.u * 24)
                width: chipRow.implicitWidth + height
                x: shoulders.margin; y: shoulders.bandTop + shoulders.side * 0.48 - height / 2
                cut: height * 0.3
                edge: Qt.rgba(root.accent.r, root.accent.g, root.accent.b, 0.6)
                glow: 0.4
                focused: activeFocus || sessionMenu.visible
                activeFocusOnTab: visible
                Accessible.role: Accessible.ComboBox
                Accessible.name: "Session: " + (root.choices[root.choiceNow] ? root.choices[root.choiceNow].title : "")
                function open() { sessionMenu.sel = root.choiceNow; sessionMenu.visible = true; sessionMenu.forceActiveFocus(); root.poke() }
                Keys.onReturnPressed: open()
                Keys.onSpacePressed: open()
                Keys.onUpPressed: open()
                Keys.onPressed: function (e) { root.typeThrough(e) }
                Row {
                    id: chipRow
                    anchors.centerIn: parent
                    spacing: root.u * 6
                    Text {
                        text: root.choices[root.choiceNow] ? root.choices[root.choiceNow].title : ""
                        color: root.fg; font.family: root.fontUi; font.pixelSize: root.labelPx * 1.05; font.weight: Font.DemiBold
                    }
                    Text { text: "▴"; color: root.accent; font.pixelSize: root.labelPx; anchors.verticalCenter: parent.verticalCenter }
                }
                MouseArea { anchors.fill: parent; cursorShape: Qt.PointingHandCursor; onClicked: sessionMenu.visible ? (sessionMenu.visible = false) : sessionChip.open() }
            }
            Glass {
                id: sessionMenu
                visible: false
                objectName: "sessionMenu"
                property int sel: 0
                x: sessionChip.x; y: sessionChip.y - height - root.u * 8
                width: Math.max(sessionChip.width, menuCol.implicitWidth + root.u * 28)
                height: menuCol.implicitHeight + root.u * 14
                cut: root.u * 10
                fill: Qt.rgba(0.02, 0.025, 0.04, 0.92)
                edge: root.accent
                glow: 0.7
                Accessible.role: Accessible.PopupMenu
                Keys.onUpPressed: sel = (sel + root.choices.length - 1) % root.choices.length
                Keys.onDownPressed: sel = (sel + 1) % root.choices.length
                Keys.onReturnPressed: pick(sel)
                Keys.onSpacePressed: pick(sel)
                Keys.onEscapePressed: { visible = false; sessionChip.forceActiveFocus() }
                function pick(i) { root.sessionIndex = root.choices[i].index; visible = false; pw.forceActiveFocus() }
                Column {
                    id: menuCol
                    anchors.centerIn: parent
                    Repeater {
                        model: root.choices
                        Rectangle {
                            width: Math.max(menuCol.width, itemText.implicitWidth + root.u * 20); height: itemText.implicitHeight + root.u * 10
                            color: index === sessionMenu.sel ? Qt.rgba(root.accent.r, root.accent.g, root.accent.b, 0.16) : "transparent"
                            border.color: index === sessionMenu.sel ? Qt.rgba(root.accent.r, root.accent.g, root.accent.b, 0.7) : "transparent"
                            Text {
                                id: itemText
                                anchors.verticalCenter: parent.verticalCenter; x: root.u * 10
                                text: modelData.title
                                color: index === root.choiceNow ? root.accent : root.fg
                                font.family: root.fontUi; font.pixelSize: root.labelPx * 1.05; font.weight: Font.Medium
                            }
                            Accessible.role: Accessible.MenuItem; Accessible.name: modelData.title
                            MouseArea { anchors.fill: parent; hoverEnabled: true; onEntered: sessionMenu.sel = index; onClicked: sessionMenu.pick(index) }
                        }
                    }
                }
            }

            TextMetrics { id: longLabel; font.family: root.fontUi; font.pixelSize: root.labelPx; font.weight: Font.DemiBold; font.letterSpacing: root.labelPx * 0.16; text: "SHUT DOWN" }
            Row {
                id: power
                // the labels show when they fit under their hexes; on a tight shoulder only the focused one does
                readonly property real room: root.width - shoulders.tabX1 - shoulders.hexR - shoulders.margin * 2
                spacing: Math.max(shoulders.hexR * 0.6, Math.min(shoulders.hexR * 2.4, (room - shoulders.hexR * 6) / 2))
                readonly property bool roomy: shoulders.hexR * 2 + spacing >= longLabel.width + root.u * 6
                x: root.width - shoulders.margin - width
                y: shoulders.bandTop + shoulders.side * 0.40 - shoulders.hexR * 0.866
                HexButton { kind: "suspend"; label: "sleep"; tint: root.accent2; r: shoulders.hexR; visible: sddm.canSuspend; objectName: "sleep"; showLabel: power.roomy || hot; onActivated: sddm.suspend() }
                HexButton { kind: "reboot"; label: "restart"; tint: root.warn; r: shoulders.hexR; visible: sddm.canReboot; objectName: "restart"; showLabel: power.roomy || hot; onActivated: sddm.reboot() }
                HexButton { kind: "poweroff"; label: "shut down"; tint: root.bad; r: shoulders.hexR; visible: sddm.canPowerOff; objectName: "shutdown"; showLabel: power.roomy || hot; onActivated: sddm.powerOff() }
            }
        }
    }

    // ---------------------------------------------------------------- choreography
    ParallelAnimation {
        id: toForm
        NumberAnimation { target: stage; property: "ringY"; to: root.focusY; duration: 820; easing.type: Easing.InOutCubic }
        NumberAnimation { target: stage; property: "ringScale"; to: root.formRingScale; duration: 820; easing.type: Easing.InOutCubic }
        SequentialAnimation {
            PauseAnimation { duration: 320 }
            ParallelAnimation {
                NumberAnimation { target: ui; property: "opacity"; to: 1; duration: 520; easing.type: Easing.OutCubic }
                NumberAnimation { target: avatar; property: "opacity"; to: 1; duration: 620; easing.type: Easing.OutCubic }
                NumberAnimation { target: brand; property: "opacity"; to: 0; duration: 380; easing.type: Easing.OutCubic }
                NumberAnimation { target: plate; property: "opacity"; to: 1; duration: 900; easing.type: Easing.OutCubic }
            }
        }
        onFinished: pw.forceActiveFocus()
    }
    SequentialAnimation {
        id: toKeyframe
        NumberAnimation { target: dial; property: "sweep"; from: 0; to: 1; duration: 360; easing.type: Easing.OutCubic }
        ParallelAnimation {
            NumberAnimation { target: ui; property: "opacity"; to: 0; duration: 240; easing.type: Easing.OutCubic }
            NumberAnimation { target: plate; property: "opacity"; to: 0; duration: 380; easing.type: Easing.InOutCubic }
            NumberAnimation { target: avatar; property: "opacity"; to: 0; duration: 300; easing.type: Easing.OutCubic }
            NumberAnimation { target: brand; property: "opacity"; to: 1; duration: 420; easing.type: Easing.InOutCubic }
            NumberAnimation { target: stage; property: "ringY"; to: root.height / 2; duration: 460; easing.type: Easing.InOutCubic }
            NumberAnimation { target: stage; property: "ringScale"; to: 1; duration: 460; easing.type: Easing.InOutCubic }
            NumberAnimation { target: bloom; property: "opacity"; to: root.keyBloom; duration: 460 }
        }
        onFinished: loginTimer.start()
    }
    SequentialAnimation {
        id: alarmAnim
        PauseAnimation { duration: 500 }
        NumberAnimation { target: dial; property: "alarm"; to: 0; duration: 1500; easing.type: Easing.InOutSine }
    }
    Text {
        visible: root.phase === "leaving"
        anchors.horizontalCenter: parent.horizontalCenter
        y: root.height * 0.82
        color: root.fg
        font.family: root.fontUi
        font.pixelSize: Math.max(16, root.u * 16)
        width: root.width * 0.9
        horizontalAlignment: Text.AlignHCenter
        wrapMode: Text.WordWrap
        text: "Signing in…"
    }
    Timer {
        id: loginTimer; interval: 30
        onTriggered: { loginWatchdog.restart(); sddm.login(root.userName, pw.text, root.sessionIndex) }
    }
    Timer {   // never strand the user on the bare ring: no answer from SDDM brings the page back
        id: loginWatchdog; interval: num("login_timeout_ms", 12000)
        onTriggered: if (root.phase === "leaving") root.recover(cfg("timeout_text", "Sign-in is taking too long. Starting over."))
    }
    Timer {   // hold the keyframe a beat after the first frame, so the greeter visibly starts from the splash's frame
        id: startTimer; interval: num("hold_ms", 260)
        onTriggered: { root.phase = "form"; toForm.start() }
    }
    property bool firstFrame: false
    property bool reportedFrame: false
    Connections {
        target: root.Window.window
        function onFrameSwapped() {
            // The animation timeout below is not evidence of a drawn frame.
            if (!root.reportedFrame) {
                root.reportedFrame = true
                console.info("bros-greeter-frame")
            }
            if (!root.firstFrame) { root.firstFrame = true; startTimer.start() }
        }
    }
    Timer { interval: 3000; running: true; onTriggered: if (!root.firstFrame) { root.firstFrame = true; startTimer.start() } }

    function recover(msg) {
        root.fuseT0 = 0
        gemModel.clear(); ghostModel.clear(); root.prevLen = 0
        pw.text = ""
        root.errorText = msg
        dial.sweep = 0
        dial.alarm = 1
        alarmAnim.restart()
        root.phase = "form"
        toForm.start()
        shakeAnim.start()
    }
    function submit() {
        if (root.phase !== "form" || root.lockedOut) return
        sessionMenu.visible = false
        root.pamMessages = []
        root.phase = "leaving"
        root.fuseT0 = root.wall(); root.kick(0.4)
        toKeyframe.start()
    }
    Connections {
        target: sddm
        ignoreUnknownSignals: true
        function onLockoutStatus(user, deadline) {
            if (user === root.userName && deadline >= -1) {
                root.lockoutClock = Math.floor(Date.now() / 1000)
                root.lockoutDeadline = deadline
            }
        }
        function onInformationMessage(message) {
            if (root.phase !== "leaving") return
            // Both PAM notices and the final auth error arrive on this signal.
            // Keep the latest messages so a translated lockout works too.
            root.pamMessages.push(String(message).trim().slice(0, 220))
            if (root.pamMessages.length > 3) root.pamMessages.shift()
        }
        function onLoginFailed() {
            if (root.phase !== "leaving") return
            loginWatchdog.stop()
            var notices = root.pamMessages.slice(0, -1)
                .map(function (line) { return line.replace(/^\((.*)\)$/, "$1") })
                .join("\n").trim()
            root.recover(root.lockedOut ? "" : (notices || cfg("error_text", "That password didn’t work. Try again.")))
        }
        function onLoginSucceeded() { loginWatchdog.stop() }
    }

    MouseArea { anchors.fill: parent; z: -1; hoverEnabled: true; onPositionChanged: root.poke(); onClicked: { sessionMenu.visible = false; pw.forceActiveFocus() } }
    Keys.onPressed: function (e) { root.poke(); root.typeThrough(e) }
    Component.onCompleted: { root.refreshChoices(); root.refreshLockout() }
}
