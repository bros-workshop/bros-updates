// BrOS "Drop In" SDDM greeter (part of HyprBro, the BrOS desktop layer) (SDDM theme API 2.0, Qt 6, QtQuick only). MIT license.
//
// The first frame is the boot chain's shared keyframe: the lit rainbow ring at the center of the screen
// with its bloom, exactly where Plymouth left it. The ring then glides up to frame the avatar and the form
// fades in. Submitting reverses that (UI out, ring back to the keyframe) and only then calls sddm.login(),
// so the desktop entrance starts from the same frame. Ambient motion stops after a minute without input.
// Behind the form sits the deck's bundled public art (never a personal wallpaper: this is pre-login), blurred
// and scrimmed by gen_greeter.py; it fades in with the form and out again before the keyframe returns.
import QtQuick
import QtQuick.Effects
import QtQuick.Window

Rectangle {
    id: root
    width: 1920; height: 1080
    color: cfg("bg", "#0b0d12")

    // ---------------------------------------------------------------- config / geometry
    function cfg(key, fallback) {
        var v = (typeof config !== "undefined" && config[key] !== undefined && config[key] !== "") ? config[key] : fallback
        return v
    }
    function num(key, fallback) { var v = Number(cfg(key, fallback)); return isNaN(v) ? fallback : v }
    readonly property bool isPrimary: cfg("form_on_every_screen", "false") === "true" || (typeof primaryScreen === "undefined") || primaryScreen
    readonly property real dpr: Screen.devicePixelRatio > 0 ? Screen.devicePixelRatio : 1
    readonly property real ss: Math.min(width, height)                     // logical short side
    readonly property real us: Math.max(ss, 720)                           // UI type/control unit: legible on compact panels
    readonly property real refs: num("ref_S", 1080)                       // asset reference (device px)
    readonly property real assetScale: ss / refs                           // asset px -> logical px
    readonly property real ringR: num("ring_r", 0.10) * ss
    readonly property real keyBloom: num("key_bloom", 0.35)
    readonly property color fg: cfg("fg", "#e8ecf4")
    readonly property color muted: cfg("muted", "#8b93a7")
    readonly property color surface: cfg("surface", "#161a22")
    readonly property color accent: cfg("accent", "#38d9de")
    readonly property color bad: cfg("bad", "#ff4545")
    readonly property string fontFamily: cfg("font", "Noto Sans")
    readonly property var rainbow: String(cfg("rainbow", "#ff4545,#ff922b,#ffdf44,#45da72,#38d9de,#5185ff,#b669ff")).split(",")
    readonly property int nHues: num("n_hues", 24)

    // form layout (center of the ring while the form shows)
    readonly property real formRingY: height * 0.42
    readonly property real formRingScale: 0.80

    // ---------------------------------------------------------------- state
    property string phase: "boot"            // boot -> form -> leaving (-> form on failure)
    property int userIndex: Math.max(0, userModel.lastIndex)
    property int sessionIndex: Math.max(0, sessionModel.lastIndex)
    property bool ambient: cfg("ambient", "true") === "true"
    property bool awake: true                // ambient motion runs while awake
    property string errorText: ""

    Timer { id: idle; interval: 60000; running: root.ambient; onTriggered: root.awake = false }

    // ---------------------------------------------------------------- password gem state
    readonly property real gemR: ss * 0.0092
    readonly property real gemStep: ss * 0.026
    readonly property int nStops: num("n_stops", rainbow.length)
    property real now: 0
    property real animUntil: 0
    property real fuseT0: 0
    property bool pending: false
    property real pendingT0: 0
    property int keyCount: 0
    property int prevLen: 0
    ListModel { id: gemModel }     // {color, born}
    ListModel { id: ghostModel }   // {slot, color, fx (1 burn, 2 scatter), t0, seed}
    function wall() { return Date.now() / 1000 }
    function gemSpring(t) {        // bouncer gems_spring: w 30 rad/s, zeta 0.42
        if (t <= 0) return 0
        var w = 30, z = 0.42, wd = w * Math.sqrt(1 - z * z)
        return 1 - Math.exp(-z * w * t) * (Math.cos(wd * t) + z / Math.sqrt(1 - z * z) * Math.sin(wd * t))
    }
    function smoothstep(a, b, x) { var t = Math.max(0, Math.min(1, (x - a) / (b - a))); return t * t * (3 - 2 * t) }
    function hash(x) { var v = Math.sin(x * 91.17 + 3.1) * 43758.5453; return v - Math.floor(v) }
    function gemSlots() { return Math.max(1, Math.floor((capsule.width - capsule.height * 1.4 - gemR * 2.4) / gemStep) + 1) }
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
        running: root.animUntil > root.now || root.pending
        onTriggered: {
            root.now = root.wall()
            for (var i = ghostModel.count - 1; i >= 0; i--) {
                var g = ghostModel.get(i)
                if (root.now - g.t0 > (g.fx === 1 ? 0.38 : 0.42)) ghostModel.remove(i)
            }
        }
    }
    function poke() { root.awake = root.ambient; if (root.ambient) idle.restart() }

    // ---------------------------------------------------------------- users / sessions (role access)
    Repeater { id: users; model: userModel; delegate: Item {
        property string uName: model.name; property string uReal: model.realName || ""
        property string uIcon: model.icon || ""; property bool uNeedsPw: model.needsPassword === undefined ? true : model.needsPassword } }
    Repeater { id: sessions; model: sessionModel; delegate: Item { property string sName: model.name || "" } }
    readonly property var curUser: users.count > 0 ? users.itemAt(Math.min(userIndex, users.count - 1)) : null
    readonly property string userName: curUser ? curUser.uName : ""
    readonly property string displayName: curUser ? (curUser.uReal.length ? curUser.uReal : curUser.uName) : ""
    readonly property string sessionName: sessions.count > 0 && sessions.itemAt(sessionIndex) ? niceSession(sessions.itemAt(sessionIndex).sName) : ""
    // the Hyprland sessions are the HyprBro desktop: say so, and keep variants apart with a short tag
    // ("Hyprland (uwsm-managed)" -> HyprBro desktop / uwsm, plain "Hyprland" next to it -> HyprBro desktop / direct)
    function sessionParts(n) {
        n = String(n)
        var m = n.match(/^(.*?)\s*\(([^)]*)\)\s*$/)
        var title = m ? m[1] : n, tag = m ? m[2].replace(/-managed$/i, "") : ""
        if (/^Hyprland$/i.test(title)) {
            title = "HyprBro desktop"
            if (!tag) for (var i = 0; i < sessions.count; i++)
                if (sessions.itemAt(i) && /^Hyprland\s*\(/i.test(sessions.itemAt(i).sName)) { tag = "direct"; break }
        }
        return { "title": title, "tag": tag }
    }
    function niceSession(n) { var p = sessionParts(n); return p.title + (p.tag ? " \u00b7 " + p.tag : "") }
    readonly property var sessionNow: sessions.count > 0 && sessions.itemAt(sessionIndex) ? sessionParts(sessions.itemAt(sessionIndex).sName) : ({ "title": "", "tag": "" })
    // SDDM's stock silhouette is not a photo: show the initial instead; any other icon is the user's own picture
    function isStockFace(p) { p = String(p || ""); return p === "" || /\/sddm\/faces\/(\.face\.icon|[^/]*default[^/]*)$/.test(p) }
    readonly property bool hasPhoto: curUser !== null && !isStockFace(curUser.uIcon)

    // ---------------------------------------------------------------- deck art (depth), hidden in the keyframe
    Image {
        id: backdrop
        readonly property string src: cfg("backdrop", "")
        source: src.length ? src : ""
        visible: src.length > 0 && status === Image.Ready
        anchors.centerIn: parent
        width: parent.width; height: parent.height
        fillMode: Image.PreserveAspectCrop
        asynchronous: true
        smooth: true
        opacity: 0
        // a slow breath of depth while awake; it rests (and stops costing frames) with the rest of the ambient motion
        scale: 1.0
        SequentialAnimation on scale {
            running: root.phase === "form" && root.awake && backdrop.visible
            loops: Animation.Infinite
            NumberAnimation { to: 1.035; duration: 14000; easing.type: Easing.InOutSine }
            NumberAnimation { to: 1.0; duration: 14000; easing.type: Easing.InOutSine }
        }
    }

    // ---------------------------------------------------------------- the ring (keyframe at start)
    Item {
        id: stage
        anchors.fill: parent
        property real ringY: root.height / 2
        property real ringScale: 1

        Image {
            id: bloom
            source: "assets/bloom.png"
            smooth: true
            width: sourceSize.width * 2 * root.assetScale * stage.ringScale
            height: width
            x: root.width / 2 - width / 2
            y: stage.ringY - height / 2
            opacity: root.keyBloom
            SequentialAnimation on opacity {
                running: root.phase === "form" && root.awake
                loops: Animation.Infinite
                NumberAnimation { to: root.keyBloom + 0.12; duration: 2400; easing.type: Easing.InOutSine }
                NumberAnimation { to: root.keyBloom - 0.04; duration: 2400; easing.type: Easing.InOutSine }
            }
        }
        // the BrOS wordmark: part of the shared keyframe (the splash ends on it); it hands over to the avatar
        // as the ring rises, and comes back when the ring returns to the keyframe on submit
        Image {
            id: brand
            source: "assets/wordmark.png"
            smooth: true
            width: sourceSize.width * root.assetScale * stage.ringScale
            height: sourceSize.height * root.assetScale * stage.ringScale
            x: root.width / 2 - width / 2
            y: stage.ringY - height / 2
            opacity: 1
        }
        // avatar inside the ring
        Item {
            id: avatar
            width: (root.ringR - root.ss * 0.016) * 2 * stage.ringScale
            height: width
            x: root.width / 2 - width / 2
            y: stage.ringY - height / 2
            opacity: 0
            Rectangle { anchors.fill: parent; radius: width / 2; color: root.surface }
            Image {
                id: face
                anchors.fill: parent
                source: root.hasPhoto ? root.curUser.uIcon : ""
                fillMode: Image.PreserveAspectCrop
                visible: false
                smooth: true
            }
            // circular crop
            Item {
                id: faceMask
                anchors.fill: parent; visible: false; layer.enabled: true
                Rectangle { anchors.fill: parent; radius: width / 2; color: "black" }
            }
            MultiEffect {
                anchors.fill: parent
                source: face
                visible: face.status === Image.Ready
                maskEnabled: true
                maskSource: faceMask
            }
            Text {
                anchors.centerIn: parent
                visible: face.status !== Image.Ready
                text: root.displayName.length ? root.displayName.charAt(0).toUpperCase() : "?"
                color: root.fg
                font.family: root.fontFamily
                font.pixelSize: parent.height * 0.46
                font.weight: Font.ExtraLight
            }
        }
        Image {
            id: ring
            source: "assets/ring.png"
            smooth: true
            width: sourceSize.width * root.assetScale * stage.ringScale
            height: width
            x: root.width / 2 - width / 2
            y: stage.ringY - height / 2
        }
        // one spark running along the ring itself while the form waits (on the stroke, so it reads as light in
        // the ring rather than a stray mark beside it)
        Item {
            id: comet
            visible: root.phase === "form" && root.awake && root.isPrimary
            property real a: 0
            NumberAnimation on a { from: 0; to: Math.PI * 2; duration: 5200; loops: Animation.Infinite; running: comet.visible }
            Repeater {
                model: 10
                Image {
                    source: "assets/dot_m_" + (Math.floor(((comet.a - index * 0.045) / (Math.PI * 2) % 1 + 1) % 1 * root.nHues) % root.nHues) + ".png"
                    readonly property real th: comet.a - index * 0.05
                    readonly property real r: root.ringR * stage.ringScale
                    width: sourceSize.width * root.assetScale; height: width
                    x: root.width / 2 + r * Math.sin(th) - width / 2
                    y: stage.ringY - r * Math.cos(th) - height / 2
                    opacity: 0.85 * Math.pow(1 - index / 10, 2)
                }
            }
        }
    }

    // ---------------------------------------------------------------- form (primary screen only)
    Item {
        id: ui
        anchors.fill: parent
        visible: root.isPrimary
        opacity: 0

        // clock
        Column {
            anchors.horizontalCenter: parent.horizontalCenter
            y: root.height * 0.09
            spacing: root.us * 0.006
            Text {
                id: clock
                anchors.horizontalCenter: parent.horizontalCenter
                color: root.fg
                font.family: root.fontFamily
                font.pixelSize: root.us * 0.092
                font.weight: Font.ExtraLight
                font.letterSpacing: root.us * 0.002
                font.features: { "tnum": 1 }
                text: Qt.formatTime(new Date(), cfg("clock_format", "HH:mm"))
            }
            Text {
                id: date
                anchors.horizontalCenter: parent.horizontalCenter
                color: Qt.lighter(root.muted, 1.25)
                font.family: root.fontFamily
                font.pixelSize: Math.max(12, root.us * 0.0155)
                font.weight: Font.DemiBold
                font.letterSpacing: font.pixelSize * 0.28
                font.capitalization: Font.AllUppercase
                text: Qt.formatDate(new Date(), cfg("date_format", "dddd  \u00b7  MMMM d"))
            }
        }
        Timer {
            interval: 1000; repeat: true; running: root.phase !== "leaving"
            onTriggered: { var d = new Date(); clock.text = Qt.formatTime(d, cfg("clock_format", "HH:mm")); date.text = Qt.formatDate(d, cfg("date_format", "dddd  \u00b7  MMMM d")) }
        }

        // name (click to switch user when there are several)
        Text {
            id: nameText
            anchors.horizontalCenter: parent.horizontalCenter
            y: root.formRingY + root.ringR * root.formRingScale + root.us * 0.036
            color: root.fg
            font.family: root.fontFamily
            font.pixelSize: root.us * 0.027
            font.weight: Font.Medium
            font.letterSpacing: root.us * 0.0008
            text: root.displayName + (users.count > 1 ? "  \u2039 \u203a" : "")
            Accessible.role: users.count > 1 ? Accessible.Button : Accessible.StaticText
            Accessible.name: users.count > 1 ? "User " + root.displayName + ", click for the next user" : "User " + root.displayName
            MouseArea {
                anchors.fill: parent; enabled: users.count > 1; cursorShape: Qt.PointingHandCursor
                onClicked: { root.userIndex = (root.userIndex + 1) % users.count; pw.text = ""; root.poke() }
            }
        }

        // password capsule: same look as the Plymouth prompt (rainbow hairline, rainbow bullets)
        Item {
            id: capsule
            width: root.us * 0.30
            height: root.us * 0.048
            anchors.horizontalCenter: parent.horizontalCenter
            y: nameText.y + nameText.height + root.us * 0.026
            property real shake: 0
            transform: Translate { x: capsule.shake }
            Rectangle {
                anchors.fill: parent
                radius: height / 2
                gradient: Gradient {
                    orientation: Gradient.Horizontal
                    GradientStop { position: 0.0; color: root.rainbow[0] }
                    GradientStop { position: 0.33; color: root.rainbow[Math.min(2, root.rainbow.length - 1)] }
                    GradientStop { position: 0.66; color: root.rainbow[Math.min(4, root.rainbow.length - 1)] }
                    GradientStop { position: 1.0; color: root.rainbow[root.rainbow.length - 1] }
                }
                opacity: root.errorText.length ? 0 : (pw.activeFocus ? 1 : 0.6)
                Behavior on opacity { NumberAnimation { duration: 180 } }
            }
            Rectangle {   // wrong password: the hairline goes the deck's "bad" color until the next key
                anchors.fill: parent; radius: height / 2
                color: root.bad
                opacity: root.errorText.length ? 1 : 0
                Behavior on opacity { NumberAnimation { duration: 180 } }
            }
            Rectangle {
                anchors.fill: parent; anchors.margins: Math.max(1.5, root.ss * 0.0014)
                radius: height / 2
                color: Qt.rgba(root.surface.r, root.surface.g, root.surface.b, 0.96)
            }
            TextInput {
                id: pw
                anchors.fill: parent
                anchors.leftMargin: parent.height * 0.7; anchors.rightMargin: parent.height * 0.7
                echoMode: TextInput.Password
                color: "transparent"; selectionColor: "transparent"; selectedTextColor: "transparent"
                cursorVisible: false
                cursorDelegate: Item {}
                font.pixelSize: parent.height * 0.4
                verticalAlignment: TextInput.AlignVCenter
                focus: true
                enabled: root.phase === "form"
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
                visible: pw.text.length === 0
                text: root.errorText.length ? root.errorText : cfg("placeholder", "password")
                color: root.errorText.length ? Qt.lighter(root.bad, 1.3) : root.muted
                font.family: root.fontFamily
                font.pixelSize: Math.max(12, capsule.height * 0.36)
                font.weight: root.errorText.length ? Font.Medium : Font.Normal
                font.letterSpacing: root.errorText.length ? 0 : font.pixelSize * 0.08
                opacity: root.errorText.length ? 1 : 0.85
            }
            // password gems: the same glyphs, timings and springs as bouncer's lock screen (bouncer/src/gems.h)
            Item {
                id: gemRow
                anchors.fill: parent
                readonly property real x0: capsule.height * 0.7 + root.gemR * 1.2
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
                            Image {   // glow: rest 0.22, +0.85 decaying over 0.30 s, breathing while the login is pending
                                source: "assets/gemglow_" + model.color + ".png"
                                width: sourceSize.width / 2 * root.assetScale; height: width
                                x: -width / 2; y: -height / 2
                                opacity: Math.min(1, 0.22 + 0.85 * Math.exp(-gem.t / 0.30)
                                         + (root.pending ? 0.35 * (0.5 + 0.5 * Math.sin((root.now - root.pendingT0) * 6.5 - index * 0.7)) : 0)) * (1 - gem.fk)
                            }
                            Image {
                                source: "assets/gem_" + model.color + ".png"
                                width: sourceSize.width / 2 * root.assetScale; height: width
                                x: -width / 2; y: -height / 2
                            }
                            Image {   // birth flash (tau 0.07 s); the fuse turns the gem white
                                source: "assets/gem_flash.png"
                                width: sourceSize.width / 2 * root.assetScale; height: width
                                x: -width / 2; y: -height / 2
                                opacity: Math.max(Math.exp(-gem.t / 0.07), Math.min(1, gem.fk * 2.2))
                            }
                        }
                    }
                }
                Repeater {   // leaving gems: backspace = shatter + burn (0.38 s), clear = scatter (0.42 s)
                    model: ghostModel
                    Item {
                        id: ghost
                        readonly property real len: model.fx === 1 ? 0.38 : 0.42
                        readonly property real k: Math.max(0, Math.min(1, (root.now - model.t0) / len))
                        x: gemRow.x0 + model.slot * root.gemStep
                        y: gemRow.cy
                        Image {
                            visible: model.fx === 1
                            source: "assets/gem_ember.png"
                            width: sourceSize.width / 2 * root.assetScale * (0.7 + 1.4 * ghost.k); height: width
                            x: -width / 2; y: -height / 2
                            opacity: (1 - ghost.k) * 0.95
                        }
                        property real seedv: model.seed
                        Repeater {
                            model: 6
                            Image {
                                readonly property real ac: (index + 0.5) * Math.PI / 3 - Math.PI
                                readonly property real sp: (ghost.fxv === 2 ? 3.4 : 1.7) * (0.7 + 0.6 * root.hash(ghost.seedv * 13 + index))
                                readonly property real ang: (root.hash(ghost.seedv * 7 + index) - 0.5) * (ghost.fxv === 2 ? 8 : 4.5) * ghost.k
                                readonly property real ox: (Math.cos(ac) * sp * ghost.k) * root.gemR
                                readonly property real oy: (Math.sin(ac) * sp * ghost.k + (ghost.fxv === 1 ? -ghost.k * ghost.k : 1.6 * ghost.k * ghost.k)) * root.gemR
                                source: "assets/shard_" + ghost.colorv + "_" + index + ".png"
                                width: sourceSize.width / 2 * root.assetScale; height: width
                                x: -width / 2 + ox; y: -height / 2 + oy
                                rotation: ang * 180 / Math.PI
                                scale: 1 - 0.35 * ghost.k
                                opacity: 1 - root.smoothstep(0.4, 1, ghost.k)
                            }
                        }
                        property int fxv: model.fx
                        property int colorv: model.color
                    }
                }
                Rectangle {   // the fuse: a sweep of light across the row on submit
                    visible: root.fuseT0 > 0 && root.now - root.fuseT0 < 0.35
                    readonly property real k: Math.min(1, (root.now - root.fuseT0) / 0.30)
                    height: root.gemR * 1.8; width: root.gemR * 7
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

        // caps lock: the only hint worth giving before a password is typed
        Text {
            anchors.horizontalCenter: parent.horizontalCenter
            y: capsule.y + capsule.height + root.us * 0.016
            visible: typeof keyboard !== "undefined" && keyboard && keyboard.capsLock === true
            text: "caps lock is on"
            color: root.accent
            font.family: root.fontFamily
            font.pixelSize: Math.max(12, root.us * 0.0145)
            font.weight: Font.Medium
            font.letterSpacing: font.pixelSize * 0.1
        }

        // bottom bar: session (left), power (right)
        Item {
            id: bar
            anchors.left: parent.left; anchors.right: parent.right; anchors.bottom: parent.bottom
            anchors.margins: root.us * 0.032
            height: root.us * 0.042

            Rectangle {
                id: sessionPill
                anchors.left: parent.left; anchors.verticalCenter: parent.verticalCenter
                height: parent.height; width: sessionLabel.implicitWidth + height
                radius: height / 2
                color: Qt.rgba(root.surface.r, root.surface.g, root.surface.b, sessMouse.containsMouse ? 0.95 : 0.72)
                border.color: sessMouse.containsMouse ? root.accent : Qt.rgba(root.muted.r, root.muted.g, root.muted.b, 0.35)
                visible: sessions.count > 0
                Accessible.role: Accessible.Button
                Accessible.name: "Session: " + root.sessionName
                Row {
                    id: sessionLabel
                    anchors.centerIn: parent
                    spacing: root.us * 0.008
                    Text {
                        anchors.verticalCenter: parent.verticalCenter
                        text: root.sessionNow.title
                        color: root.fg; font.family: root.fontFamily; font.pixelSize: Math.max(12, sessionPill.height * 0.40)
                        font.weight: Font.Medium
                    }
                    Text {   // the variant, small and tracked: uwsm / direct / x11 ...
                        anchors.verticalCenter: parent.verticalCenter
                        visible: root.sessionNow.tag.length > 0
                        text: root.sessionNow.tag
                        color: root.accent; font.family: root.fontFamily; font.pixelSize: Math.max(10, sessionPill.height * 0.30)
                        font.weight: Font.DemiBold; font.capitalization: Font.AllUppercase; font.letterSpacing: font.pixelSize * 0.18
                    }
                    Text {
                        anchors.verticalCenter: parent.verticalCenter
                        visible: sessions.count > 1
                        text: "\u25be"
                        color: root.muted; font.pixelSize: Math.max(12, sessionPill.height * 0.40)
                    }
                }
                MouseArea { id: sessMouse; anchors.fill: parent; hoverEnabled: true; enabled: sessions.count > 1
                    onClicked: { sessionMenu.visible = !sessionMenu.visible; root.poke() } }
            }
            Rectangle {
                id: sessionMenu
                visible: false
                objectName: "sessionMenu"
                anchors.left: sessionPill.left; anchors.bottom: sessionPill.top; anchors.bottomMargin: root.ss * 0.01
                width: Math.max(sessionPill.width, menuCol.implicitWidth + root.ss * 0.03)
                height: menuCol.implicitHeight + root.ss * 0.016
                radius: root.us * 0.012
                color: Qt.rgba(root.surface.r, root.surface.g, root.surface.b, 0.94)
                border.color: Qt.rgba(root.muted.r, root.muted.g, root.muted.b, 0.35)
                Column {
                    id: menuCol
                    anchors.centerIn: parent
                    Repeater {
                        model: sessionModel
                        Text {
                            text: root.niceSession(model.name)
                            color: index === root.sessionIndex ? root.accent : root.fg
                            font.family: root.fontFamily; font.pixelSize: Math.max(12, root.us * 0.017)
                            topPadding: root.us * 0.006; bottomPadding: root.us * 0.006
                            Accessible.role: Accessible.MenuItem; Accessible.name: text
                            MouseArea { anchors.fill: parent; onClicked: { root.sessionIndex = index; sessionMenu.visible = false; pw.forceActiveFocus() } }
                        }
                    }
                }
            }

            Row {
                anchors.right: parent.right; anchors.verticalCenter: parent.verticalCenter
                spacing: root.us * 0.012
                PowerButton { kind: "suspend"; visible: sddm.canSuspend; onActivated: sddm.suspend() }
                PowerButton { kind: "reboot"; visible: sddm.canReboot; onActivated: sddm.reboot() }
                PowerButton { kind: "poweroff"; visible: sddm.canPowerOff; onActivated: sddm.powerOff() }
            }
        }
    }

    // ---------------------------------------------------------------- choreography
    ParallelAnimation {
        id: toForm
        NumberAnimation { target: stage; property: "ringY"; to: root.formRingY; duration: 820; easing.type: Easing.InOutCubic }
        NumberAnimation { target: stage; property: "ringScale"; to: root.formRingScale; duration: 820; easing.type: Easing.InOutCubic }
        SequentialAnimation {
            PauseAnimation { duration: 320 }
            ParallelAnimation {
                NumberAnimation { target: ui; property: "opacity"; to: 1; duration: 520; easing.type: Easing.OutCubic }
                NumberAnimation { target: avatar; property: "opacity"; to: 1; duration: 620; easing.type: Easing.OutCubic }
                NumberAnimation { target: brand; property: "opacity"; to: 0; duration: 380; easing.type: Easing.OutCubic }
                NumberAnimation { target: backdrop; property: "opacity"; to: 1; duration: 900; easing.type: Easing.OutCubic }
            }
        }
        onFinished: pw.forceActiveFocus()
    }
    ParallelAnimation {
        id: toKeyframe
        NumberAnimation { target: ui; property: "opacity"; to: 0; duration: 240; easing.type: Easing.OutCubic }
        NumberAnimation { target: backdrop; property: "opacity"; to: 0; duration: 380; easing.type: Easing.InOutCubic }
        NumberAnimation { target: avatar; property: "opacity"; to: 0; duration: 300; easing.type: Easing.OutCubic }
        NumberAnimation { target: brand; property: "opacity"; to: 1; duration: 420; easing.type: Easing.InOutCubic }
        NumberAnimation { target: stage; property: "ringY"; to: root.height / 2; duration: 460; easing.type: Easing.InOutCubic }
        NumberAnimation { target: stage; property: "ringScale"; to: 1; duration: 460; easing.type: Easing.InOutCubic }
        NumberAnimation { target: bloom; property: "opacity"; to: root.keyBloom; duration: 460 }
        onFinished: loginTimer.start()
    }
    Timer {
        id: loginTimer; interval: 30
        onTriggered: { loginWatchdog.restart(); sddm.login(root.userName, pw.text, root.sessionIndex) }
    }
    Timer {
        // never strand the user on the bare ring: if SDDM gives no answer, bring the form back
        id: loginWatchdog; interval: 12000
        onTriggered: if (root.phase === "leaving") root.recover(cfg("timeout_text", "no answer. try again, BrOS."))
    }
    Timer {
        // hold the keyframe for a beat after the first frame is on screen, so the greeter visibly starts
        // from the frame the retained splash left behind
        id: startTimer; interval: num("hold_ms", 260)
        onTriggered: { root.phase = "form"; toForm.start() }
    }
    property bool firstFrame: false
    Connections {
        target: root.Window.window
        function onFrameSwapped() { if (!root.firstFrame) { root.firstFrame = true; startTimer.start() } }
    }
    Timer { interval: 3000; running: true; onTriggered: if (!root.firstFrame) { root.firstFrame = true; startTimer.start() } }

    function recover(msg) {
        root.fuseT0 = 0
        gemModel.clear(); ghostModel.clear(); root.prevLen = 0
        pw.text = ""
        root.errorText = msg
        root.phase = "form"
        toForm.start()
        shakeAnim.start()
    }

    function submit() {
        if (root.phase !== "form") return
        sessionMenu.visible = false
        root.phase = "leaving"
        root.fuseT0 = root.wall(); root.kick(0.4)
        toKeyframe.start()
    }

    Connections {
        target: sddm
        function onLoginFailed() { loginWatchdog.stop(); root.recover(cfg("error_text", "nope. try again, BrOS.")) }
        function onLoginSucceeded() { loginWatchdog.stop() }
    }

    // any key or pointer motion wakes the ambient motion and focuses the field
    MouseArea { anchors.fill: parent; z: -1; hoverEnabled: true; onPositionChanged: root.poke(); onClicked: { sessionMenu.visible = false; pw.forceActiveFocus() } }
    Component.onCompleted: { if (!root.isPrimary) { ui.visible = false } }
}
