import QtQuick
import "../adaptive" as A

// What a hand does, drawn. It plays a few times by itself, and the mouse swipes for whoever wants to try it. Nothing here
// opens a camera or turns the real desktop. The rules are High Five's (highfive/engine/gestures.cpp): a swipe is quick, the
// cube goes along once it is plain that this is one, stopping short changes nothing, and so does the hand's way back.
Item {
    id: stage
    property var panel: null
    readonly property var app: panel?.app
    readonly property string ref: panel?.shown?.ref || ""
    readonly property bool calm: !!app?.calm
    readonly property bool tall: height > width * .8
    // The picture stays on the last thing pointed at.
    property bool stops: false
    onRefChanged: if (ref) { stops = ref === "highfive.stop"; over.stop(); trying = false; again() }
    // While a length is pointed at, the last line says what it costs.
    readonly property string price: ref === "highfive.reach" && !trying ? panel?.fields[ref]?.choices?.find(c => c.value === far)?.help || "" : ""
    readonly property string far: String(ref === "highfive.reach" ? panel.shown.value : panel?.value("highfive.reach") || "medium")
    onFarChanged: again()
    // How far the hand goes for one side, in centimeters and as a part of the picture's width, and where the cube joins in.
    readonly property real cm: ({ short: 15, long: 23 })[far] || 18
    readonly property real reach: cm / 72
    readonly property real clear: 10 / cm

    property bool trying: false
    property real palm: 1       // 0 hand away, 1 hand up
    property real wake: 0       // 1 while the hand is quick
    property real away: 0       // where the hand is, in swipes from the middle
    property real move: 0       // how far that moves the cube
    property real side: 1       // the desktop in front: 0, 1 or 2
    property real held: 0       // how much of the half second Big Bro waits is over
    property real voice: 1
    property string say: ""

    function smooth(t, from, to) {
        const u = Math.max(0, Math.min(1, (t - from) / (to - from)))
        return u * u * (3 - 2 * u)
    }
    function band(x) {
        const room = Math.min(1, x > 0 ? side : 2 - side), over = Math.abs(x) - room
        return over <= 0 ? x : Math.sign(x) * (room + .12 * (1 - Math.exp(-over / .12)))
    }
    // How far the cube has turned when the hand has gone this far.
    function along(gone) { return Math.sign(gone) * Math.max(0, Math.min(1, (Math.abs(gone) - clear) / (1 - clear))) }
    function drop(goes) {
        const next = Math.max(0, Math.min(2, side - (goes ? Math.sign(move) : 0)))
        say = goes ? "It turns" : "Too short, so you stay"
        settle.from = side - move
        settle.to = next
        move = 0
        settle.restart()
    }
    NumberAnimation { id: settle; target: stage; property: "side"; duration: 420; easing.type: Easing.OutBack; easing.overshoot: .7 }

    function again() {
        if (trying) return
        show.stop()
        rest()
        if (!calm && visible && panel) show.start()
    }
    // One picture that says it all on a calm desktop: a swipe under way. After the show the hand is back in the middle.
    function rest() {
        settle.stop()
        palm = 1; side = 1; held = 1; voice = 0
        away = calm && !stops ? .8 : 0
        move = calm && !stops ? along(away) : 0
        wake = calm && !stops ? 1 : 0
        say = stops ? "Hold up your palm and he stops" : "Swipe your open hand sideways"
    }
    onPanelChanged: again()
    onVisibleChanged: again()
    onCalmChanged: again()

    // The show: a swipe there, one back, and one that stops short.
    property real clock: 0
    NumberAnimation { id: show; target: stage; property: "clock"; from: 0; to: 10; duration: 10000; loops: 3; onFinished: stage.rest() }
    onClockChanged: {
        const t = clock
        if (trying || !show.running) return
        if (stops) {
            palm = smooth(t, 3, 3.4) - smooth(t, 7.4, 7.8)
            held = Math.max(0, Math.min(1, (t - 3.4) / .5)) * (t < 7.6 ? 1 : 0)
            voice = t < 3.9 ? 1 : t < 8.4 ? 1 - smooth(t, 3.9, 4.05) : smooth(t, 8.4, 8.8)
            say = t < 3 || t > 8.4 ? "Big Bro is talking" : t < 3.9 ? "Hold up your palm" : "He stops"
            return
        }
        const there = smooth(t, 1, 1.5), back = smooth(t, 4.6, 5.1), short = smooth(t, 7.7, 8)
        palm = 1
        away = there * (1 - smooth(t, 2.6, 3.5)) - back * (1 - smooth(t, 6, 6.9)) + .74 * short * (1 - smooth(t, 8.3, 9))
        wake = Math.max(there * (1 - smooth(t, 1.5, 1.8)), back * (1 - smooth(t, 5.1, 5.4)), short * (1 - smooth(t, 8, 8.2)))
        side = 1 - along(there) + along(back)
        move = along(.74 * short) * (1 - smooth(t, 8.15, 8.5))
        say = t < 1.3 ? "Swipe your open hand sideways" : t < 2.6 ? "The cube turns with it" : t < 4.3 ? "Bring it back, and nothing turns"
            : t < 6 ? "Swipe the other way" : t < 7.4 ? "And you are back" : t < 7.9 ? "Stop short" : "You stay where you are"
    }

    Timer { id: over; interval: 6000; onTriggered: { stage.trying = false; stage.again() } }
    NumberAnimation { id: glide; target: stage; property: "away"; to: 0; duration: 260; easing.type: Easing.OutCubic }
    NumberAnimation { id: calmer; target: stage; property: "wake"; to: 0; duration: 220 }
    NumberAnimation { id: hold; target: stage; property: "held"; from: 0; to: 1; duration: 500; onFinished: { stage.voice = 0; stage.say = "He stops" } }
    Behavior on voice { enabled: stage.trying; NumberAnimation { duration: 140 } }
    MouseArea {
        id: mouse
        anchors.fill: parent
        activeFocusOnTab: true
        Accessible.role: Accessible.Button; Accessible.name: "Play it again"; Accessible.onPressAction: stage.again()
        Keys.onSpacePressed: stage.again()
        Keys.onReturnPressed: stage.again()
        hoverEnabled: true
        cursorShape: pressed ? Qt.ClosedHandCursor : Qt.OpenHandCursor
        property real down: 0    // where the button went down
        property real from: 0    // where this swipe counts from, in swipes
        property real low: 0     // how far the hand has come back since it turned the cube
        property int turned: 0   // which way it turned it, until the next swipe begins
        property bool quick: false
        property real lastX: 0
        property real lastT: 0
        property real speed: 0   // centimeters a second
        onPressed: event => {
            over.stop(); show.stop(); glide.stop(); calmer.stop()
            if (settle.running) settle.complete()
            if (!stage.trying) { stage.trying = true; stage.side = 1 }
            down = lastX = event.x; lastT = Date.now(); speed = from = turned = 0; quick = false
            stage.move = stage.away = stage.wake = 0; stage.palm = 1
            if (stage.stops) { stage.voice = 1; stage.say = "Hold it up"; hold.restart() }
            else stage.say = "Now swipe sideways"
        }
        onPositionChanged: event => {
            if (!pressed || stage.stops) return
            const now = Date.now(), dt = Math.max(1, now - lastT) / 1000, one = stage.width * stage.reach
            speed += ((event.x - lastX) / one * stage.cm / dt - speed) * Math.min(1, dt / .05)
            lastX = event.x; lastT = now
            const at = stage.away = (event.x - down) / one
            stage.wake = Math.max(0, Math.min(1, Math.abs(speed) / 45 - .4))
            if (turned) {
                low = turned > 0 ? Math.min(low, at) : Math.max(low, at)
                if ((at - low) * turned > .15) { from = low; turned = 0; quick = false }
                else if ((at - from) * turned < -.15) { turned = 0; quick = false }
                else {
                    if ((low - at) * turned > -.01 && Math.abs(at - from) < .8) stage.say = "The way back turns nothing"
                    return
                }
            }
            quick = quick || Math.abs(speed) > 45
            const gone = at - from
            if (!quick) { stage.say = Math.abs(gone) > .5 ? "A little quicker" : "Now swipe sideways"; return }
            const got = stage.along(gone)
            if (got && settle.running) settle.complete()
            stage.move = stage.band(got)
            stage.say = "The cube turns with it"
            if (Math.abs(got) >= 1) { turned = Math.sign(got); low = at; stage.drop(true) }
        }
        function up() {
            over.restart()
            if (stage.stops) {
                hold.stop()
                if (stage.voice > 0) { stage.held = 0; stage.say = "Hold it up for half a second" }
                return
            }
            if (stage.move) stage.drop(Math.abs(stage.move) >= .5)
            glide.restart(); calmer.restart()
        }
        onReleased: up()
        onCanceled: up()
    }

    A.Prism { anchors.fill: parent; beam: true; edge: stage.stops ? "#4de6ef" : "#ffc46b"; side: "#aa85ff" }

    // The cube, seen from outside. Each side is a desktop of its own.
    component Desktop: Item {
        id: desk
        required property int which
        readonly property color tint: ["#ff9a86", "#6fdde2", "#a9a2ff"][which]
        readonly property var windows: [[[0, 1]], [[0, .495], [.505, .495]], [[0, .655], [.665, .335]]][which]
        width: 640; height: 360
        Image {
            anchors.fill: parent; fillMode: Image.PreserveAspectCrop; sourceSize.width: 960; asynchronous: true; smooth: true
            source: stage.app ? stage.app.localUrl(stage.app.ridingDeck?.wallpaper || stage.app.rootPath + "/qoopa/assets/house-stock.jpg") : ""
            Rectangle { anchors.fill: parent; z: -1; color: "#14233a" }
        }
        Rectangle {
            width: parent.width; height: 20; color: "#e60d1322"
            Row {
                x: 10; y: 6; spacing: 6
                Repeater { model: 3; Rectangle { required property int index; width: index === desk.which ? 22 : 8; height: 8; radius: 4; color: index === desk.which ? desk.tint : "#4b5b78" } }
            }
            Rectangle { anchors.centerIn: parent; width: 78; height: 5; radius: 2.5; color: "#aebfd4" }
        }
        Repeater {
            model: desk.windows
            Rectangle {
                id: win
                required property var modelData
                required property int index
                x: 10 + modelData[0] * 620; y: 30; width: modelData[1] * 620; height: 320; radius: 10
                color: "#f5121a2c"; border.width: 2; border.color: index ? "#3a4b66" : desk.tint
                Rectangle { x: 18; y: 18; width: Math.min(130, win.width * .4); height: 9; radius: 4.5; color: win.index ? "#8fa7c0" : desk.tint }
                // Words, a picture beside words, or a player and its list.
                Rectangle {
                    visible: desk.which > 0 && !win.index
                    x: 18; y: 44; width: win.width - 36; height: 128; radius: 7
                    gradient: Gradient { orientation: Gradient.Horizontal; GradientStop { position: 0; color: Qt.darker(desk.tint, 1.7) } GradientStop { position: 1; color: "#26395a" } }
                    Rectangle { visible: desk.which === 2; anchors.centerIn: parent; width: 54; height: 54; radius: 27; color: "transparent"; border.width: 6; border.color: "#dfe6ff" }
                    Repeater {
                        model: desk.which === 1 ? 2 : 0
                        Rectangle { required property int index; x: 30 + index * 74; anchors.bottom: parent.bottom; width: 96; height: 60 + index * 26; radius: 5; color: index ? "#5fb9c4" : "#3f8795" }
                    }
                }
                Column {
                    x: 18; y: desk.which > 0 && !win.index ? 192 : 50; spacing: 13
                    Repeater {
                        model: desk.which > 0 && !win.index ? 5 : 11
                        Rectangle { required property int index; width: (win.width - 36) * [.92, .78, .86, .5, .95, .7, .88, .62, .8, .9, .44][index]; height: 7; radius: 3.5; color: index % 4 === 3 ? "#5c7391" : "#3c4e69" }
                    }
                }
            }
        }
    }
    Item {
        id: cube
        // Turned about the middle of the cube, half a side behind the picture. Qt's own Rotation leaves that depth out.
        function place(a) {
            const half = width / 2, eye = width * 1.9, middle = Qt.vector3d(half, height / 2, 0)
            const there = Qt.matrix4x4(), back = Qt.matrix4x4()
            there.translate(middle); back.translate(middle.times(-1))
            return there.times(Qt.matrix4x4(Math.cos(a), 0, 0, half * Math.sin(a), 0, 1, 0, 0, 0, 0, 1, 0,
                                            Math.sin(a) / eye, 0, 0, 1 + half * (1 - Math.cos(a)) / eye)).times(back)
        }
        visible: !stage.stops
        height: Math.min(stage.height * (stage.tall ? .4 : .43), stage.width * .66 * 9 / 16); width: height * 16 / 9
        x: (stage.width - width) / 2; y: stage.height * (stage.tall ? .08 : .06)
        Repeater {
            model: 3
            Item {
                id: face
                required property int index
                readonly property real turned: (index - stage.side + stage.move) * 90
                anchors.fill: parent
                visible: Math.abs(turned) < 89.5
                z: 90 - Math.abs(turned)
                transform: Matrix4x4 { matrix: cube.place(face.turned * Math.PI / 180) }
                Desktop {
                    which: face.index
                    transformOrigin: Item.TopLeft; scale: cube.width / width
                    layer.enabled: true; layer.smooth: true; layer.mipmap: true; layer.textureSize: Qt.size(960, 540)
                }
                Rectangle { anchors.fill: parent; color: "#050b14"; opacity: .6 * (1 - Math.cos(face.turned * Math.PI / 180)) }
            }
        }
    }

    // Big Bro, talking.
    Column {
        id: bigbro
        visible: stage.stops
        x: stage.width * (stage.tall ? .5 : .68) - width / 2; y: stage.height * (stage.tall ? .2 : .42) - height / 2
        spacing: 6
        Image {
            source: stage.app ? stage.app.localUrl(stage.app.rootPath + "/bigbro/customize/crystal.png") : ""
            width: Math.min(implicitWidth, stage.width * (stage.tall ? .8 : .5)); fillMode: Image.PreserveAspectFit; mipmap: true; opacity: .5 + .5 * stage.voice
        }
        Row {
            anchors.horizontalCenter: parent.horizontalCenter; height: 54; spacing: 4
            Repeater {
                model: 27
                Rectangle {
                    required property int index
                    readonly property real beat: Math.abs(Math.sin(stage.clock * (7 + index % 5) + index * 1.7) * Math.cos(stage.clock * 3.1 + index * .45))
                    anchors.verticalCenter: parent.verticalCenter
                    width: 4; radius: 2; height: 4 + 50 * stage.voice * beat * Math.sin((index + 1) / 28 * Math.PI)
                    color: Qt.hsla(.47 + index * .012, .72, .7, .4 + .6 * stage.voice)
                }
            }
        }
    }

    // What a quick hand leaves behind it.
    Repeater {
        model: [[-1.62, .5], [-1.1, .8], [-.55, 1], [-.1, .7]]
        Rectangle {
            required property var modelData
            readonly property int way: stage.away < 0 ? -1 : 1
            readonly property real long: Math.min(Math.abs(stage.away) * stage.reach * stage.width, hand.size * 2.2) * modelData[1] * stage.wake
            visible: !stage.stops && stage.wake > .02
            width: long; height: Math.max(2, hand.size * .035); radius: height / 2
            x: hand.x + hand.width / 2 - way * hand.size * .62 - (way > 0 ? long : 0)
            y: hand.y + hand.height + (modelData[0] - .75) * hand.size
            opacity: stage.wake
            gradient: Gradient {
                orientation: Gradient.Horizontal
                GradientStop { position: way > 0 ? 0 : 1; color: "#00ffc46b" }
                GradientStop { position: way > 0 ? 1 : 0; color: "#b0ffc46b" }
            }
        }
    }

    // A hand as a mirror shows it. Lengths are parts of the palm.
    Canvas {
        id: hand
        readonly property bool aside: stage.stops && !stage.tall
        readonly property real size: Math.min(stage.height * (aside ? .32 : stage.tall ? .195 : .185), stage.width * .2, (stage.height - low - 18) / 2.61)
        readonly property real ring: stage.stops ? stage.held : 0
        width: size * 2.6; height: size * 2.75
        // The arm ends where the words begin.
        readonly property real low: aside ? 42 : stage.tall ? 34 : 26
        readonly property real arm: aside || stage.tall ? .5 : .24
        x: stage.width * (aside ? .3 : .5) - width / 2 + (stage.stops ? 0 : stage.away * stage.reach * stage.width)
        y: stage.height - low - height + (1 - stage.palm) * size * .7
        opacity: stage.palm
        transformOrigin: Item.Bottom
        rotation: stage.stops ? 0 : 9 * Math.max(-1.2, Math.min(1.2, stage.away)) // an arm swings around its elbow
        renderStrategy: Canvas.Cooperative
        onRingChanged: requestPaint()
        onSizeChanged: requestPaint()
        // [x, y, half the width] from the knuckle to the tip.
        readonly property var open: [
            [[-.12, -.2, .22], [-.4, -.44, .15], [-.66, -.7, .118], [-.84, -.95, .1]],
            [[-.27, -.86, .135], [-.38, -1.26, .112], [-.46, -1.6, .094]],
            [[-.04, -.92, .14], [-.05, -1.38, .116], [-.055, -1.76, .096]],
            [[.19, -.87, .135], [.25, -1.29, .111], [.3, -1.63, .092]],
            [[.39, -.74, .12], [.52, -1.06, .098], [.62, -1.32, .083]]]
        onPaint: {
            const c = getContext("2d"), s = size, edge = Math.max(1.6, s * .022)
            c.reset(); c.translate(width / 2, height - s * .75); c.lineCap = "round"
            const fingers = open.map(f => f.map(p => p.map(v => v * s)))
            const palm = [[-.27, -.84, .14], [-.04, -.9, .14], [.19, -.85, .14], [.38, -.7, .13]].map(p => [[.02 * s, 0, .27 * s], p.map(v => v * s)])
            const wrist = [[.02 * s, 0, .27 * s], [.05 * s, .9 * s, .33 * s]]
            const limb = (points, more) => {
                for (let k = 0; k < points.length; ++k) {
                    const [x, y, r] = points[k]
                    c.beginPath(); c.arc(x, y, r + more, 0, 2 * Math.PI); c.fill()
                    if (!k) continue
                    const [a, b, q] = points[k - 1], turn = Math.atan2(y - b, x - a) + Math.PI / 2, dx = Math.cos(turn), dy = Math.sin(turn)
                    c.beginPath()
                    c.moveTo(a + dx * (q + more), b + dy * (q + more)); c.lineTo(x + dx * (r + more), y + dy * (r + more))
                    c.lineTo(x - dx * (r + more), y - dy * (r + more)); c.lineTo(a - dx * (q + more), b - dy * (q + more))
                    c.closePath(); c.fill()
                }
            }
            const paint = (top, low, more, parts) => {
                const fill = c.createLinearGradient(0, -1.85 * s, 0, .4 * s)
                fill.addColorStop(0, top); fill.addColorStop(1, low)
                c.fillStyle = fill
                for (const part of parts) limb(part, more)
            }
            const flat = palm.concat([wrist], fingers)
            paint("#ffe0a8", "#ff9f62", edge, flat)
            paint("#2c5f83", "#152c47", 0, flat)
            // The lines of a palm.
            c.strokeStyle = Qt.rgba(1, .82, .58, .34); c.lineWidth = Math.max(1, s * .016)
            c.beginPath(); c.moveTo(.42 * s, -.56 * s); c.quadraticCurveTo(.1 * s, -.5 * s, -.1 * s, -.76 * s); c.stroke()
            c.beginPath(); c.moveTo(-.3 * s, -.62 * s); c.quadraticCurveTo(.06 * s, -.5 * s, .02 * s, -.06 * s); c.stroke()
            for (let i = 1; i < 5; ++i) {
                const [x, y, r] = fingers[i][1]
                c.beginPath(); c.moveTo(x - r * .6, y); c.lineTo(x + r * .6, y); c.stroke()
            }
            if (ring > 0) {
                c.beginPath(); c.arc(.03 * s, -.42 * s, .27 * s, -Math.PI / 2, -Math.PI / 2 + 2 * Math.PI * Math.min(1, ring))
                c.lineWidth = .06 * s; c.strokeStyle = "#7ff0f2"; c.stroke()
            }
            // The arm runs out before the words.
            const end = c.createLinearGradient(0, .02 * s, 0, arm * s)
            end.addColorStop(0, "#00000000"); end.addColorStop(1, "#ff000000")
            c.globalCompositeOperation = "destination-out"; c.fillStyle = end; c.fillRect(-width, .02 * s, 2 * width, s)
        }
    }

    Column {
        anchors { bottom: parent.bottom; bottomMargin: stage.tall ? 24 : 18 }
        x: stage.width * (hand.aside ? .3 : .5) - width / 2
        spacing: 1
        A.Label { anchors.horizontalCenter: parent.horizontalCenter; text: stage.say; color: "#f0f7ff"; font.pixelSize: 16; font.weight: Font.DemiBold }
        A.Label {
            anchors.horizontalCenter: parent.horizontalCenter; font.pixelSize: 13; color: "#a5bbd2"
            text: stage.stops ? "Hold the mouse button here to try it" : stage.price || "Hold the mouse button and swipe to try it"
        }
    }
}
