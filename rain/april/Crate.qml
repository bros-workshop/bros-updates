import QtQuick
import QtQuick.Shapes
import "words.js" as W

// The loudest thing in the prank. It opens three times, and the third prize is the way out.
Card {
    id: card
    name: "crate"
    look: 1; wants: 660; own: 548; stays: true; spot: [.5, .5]; tint: "#ffb800"
    property int opened: 0
    property string stage: "idle"               // idle, spin, prize
    property real age: 0
    property real alone: 0                      // since the last open, or the last touch
    property bool charging: false
    property bool auto: false
    property int cents: 1150                    // BroBucks
    property real rolled: 1150
    property int remain: 3
    readonly property var prize: opened > 0 ? W.crate.prizes[opened - 1] : null
    readonly property var shades: ({COMMON: "#9aa0ae", UNCOMMON: "#2fc46b", RARE: "#3a86ff", EPIC: "#a34bff", LEGENDARY: "#ffb800"})
    function rush(ms) { return ms / show.speed }

    Connections {
        target: show
        function onBeat(dt) {
            if (card.leaving) return
            card.age += dt
            card.alone = Math.min(card.alone + dt, card.untouched + .001 + dt)
            if (card.stage === "spin" || card.opened >= 3) return
            if (card.alone >= 1.4) card.auto = true
            if (card.alone >= 2.95) card.open()
        }
    }
    function buy() {
        touch()
        if (stage === "spin" || charging || opened >= 3) return
        if (!opened) return open()
        charging = true; big.told = W.truth.buy; charge.restart()
    }
    Timer { id: charge; interval: card.rush(500); onTriggered: { big.told = ""; card.charging = false; card.open() } }
    function open() {
        if (stage === "spin" || leaving) return
        alone = 0; untouched = 0
        if (opened === 2) return jackpot()
        stage = "spin"; ++show.acts
        reel.roll(opened)
    }
    function landed() {
        --show.acts
        ++opened; --remain; stage = "prize"; alone = 1.55; untouched = 1.55
        burst(34)
        if (opened === 1) { bonus.restart(); cents += 5 }
    }
    function jackpot() {
        opened = 3; remain = 0; stage = "prize"; ++show.acts; auto = false
        burst(90)
        hold.restart()
    }
    Timer { id: hold; interval: card.rush(1900); onTriggered: { --show.acts; show.dropPill(card.x + card.width / 2, card.y + 250); card.leave() } }
    onCentsChanged: { roll.to = cents; roll.restart() }
    NumberAnimation { id: roll; target: card; property: "rolled"; duration: card.rush(700); easing.type: Easing.OutCubic }

    canvas: [
        Rectangle {
            id: box
            anchors.fill: parent; radius: 14; color: "#2a0f5e"; border.width: 5; border.color: "#ffcf33"; clip: true
            gradient: Gradient { GradientStop { position: 0; color: "#5a1fb8" } GradientStop { position: .55; color: "#331273" } GradientStop { position: 1; color: "#1c0a47" } }
            Item {
                // Slow gold rays, turning behind the crate.
                id: rays
                x: box.width / 2; y: 226; opacity: card.opened === 3 ? .95 : .42
                Behavior on opacity { NumberAnimation { duration: 200 } }
                Repeater {
                    model: 14
                    Shape {
                        required property int index
                        rotation: index * 360 / 14; transformOrigin: Item.TopLeft; width: 1; height: 1
                        ShapePath {
                            strokeWidth: 0; strokeColor: "transparent"; startX: 0; startY: 0
                            fillGradient: RadialGradient { centerX: 0; centerY: 0; centerRadius: 460; focalX: 0; focalY: 0; GradientStop { position: 0; color: "#fff3b0" } GradientStop { position: .5; color: "#b3ffb800" } GradientStop { position: 1; color: "#00ff9d00" } }
                            PathLine { x: 460; y: -48 }
                            PathLine { x: 460; y: 48 }
                            PathLine { x: 0; y: 0 }
                        }
                    }
                }
                RotationAnimator on rotation { running: !show.calm; from: 0; to: 360; duration: card.opened === 3 ? 5000 : 16000; loops: Animation.Infinite }
            }

            // ---- the shout
            Text {
                id: shout
                anchors.horizontalCenter: parent.horizontalCenter; y: 30
                text: card.stage === "prize" ? card.prize[0] : W.crate.shout; font.family: show.hud; font.pixelSize: 39; font.weight: Font.Black; font.italic: true
                color: "#fff6c9"; style: Text.Outline; styleColor: "#d1197a"
                onTextChanged: if (!show.calm) slam.restart()
                NumberAnimation { id: slam; target: shout; property: "scale"; from: 1.9; to: 1; duration: 260; easing.type: Easing.OutBack }
                SequentialAnimation on rotation { running: !show.calm; loops: Animation.Infinite; NumberAnimation { to: 1.6; duration: 420; easing.type: Easing.InOutSine } NumberAnimation { to: -1.6; duration: 420; easing.type: Easing.InOutSine } }
            }

            // ---- the offer clock, the pity counter, the wallet
            Rectangle {
                x: 22; y: 92; width: 164; height: 34; radius: 6; color: "#17062f"; border.color: "#ff2d55"; border.width: 2
                Text { anchors.centerIn: parent; text: W.crate.ends(3 - Math.floor(card.age) % 3); color: "#ff5470"; font.family: show.mono; font.pixelSize: 13; font.weight: Font.Bold }
                Stamp { anchors.centerIn: parent; words: W.crate.extended; hue: "#00d26a"; size: 19; tilt: -8; on: card.age >= 3 && card.age % 3 < 1.1 }
            }
            Rectangle {
                x: 22; y: 134; width: 164; height: 46; radius: 6; color: "#a617062f"; border.color: "#ffcf33"
                Text { anchors.centerIn: parent; width: 150; horizontalAlignment: Text.AlignHCenter; wrapMode: Text.WordWrap; text: card.remain ? W.crate.pity(card.remain) : W.crate.reel[4]; color: "#ffe38a"; font.family: show.face; font.pixelSize: 12; font.weight: Font.Bold }
            }
            Rectangle {
                id: wallet
                anchors.right: parent.right; anchors.rightMargin: 22; y: 92; width: 176; height: 50; radius: 25; color: "#17062f"; border.color: "#ffcf33"; border.width: 2
                Coin { x: 9; y: 9; width: 32; height: 32 }
                Column {
                    x: 48; anchors.verticalCenter: parent.verticalCenter
                    Text { text: W.crate.wallet(Math.round(card.rolled)); color: "#fff6c9"; font.family: show.face; font.pixelSize: 14; font.weight: Font.Black }
                    Text { text: W.crate.gift; color: "#c9a7ff"; font.family: show.face; font.pixelSize: 11 }
                }
            }
            Text {
                id: plus
                x: wallet.x + 14; y: 220; opacity: 0; text: W.crate.bonus; color: "#6dffa8"; font.family: show.face; font.pixelSize: 18; font.weight: Font.Black; style: Text.Outline; styleColor: "#083d22"
                SequentialAnimation {
                    id: bonus
                    PropertyAction { target: plus; property: "opacity"; value: 1 }
                    NumberAnimation { target: plus; property: "y"; from: 236; to: 146; duration: show.calm ? 1 : card.rush(900); easing.type: Easing.OutCubic }
                    NumberAnimation { target: plus; property: "opacity"; to: 0; duration: card.rush(500) }
                }
            }

            // ---- the crate
            Item {
                id: crate
                width: 150; height: 126; x: (box.width - width) / 2; y: 164; visible: card.stage !== "prize"
                transform: Scale { id: squash; origin.x: 75; origin.y: 126 }
                Rectangle { y: 34; width: 150; height: 92; radius: 8; color: "#b9651f"; border.color: "#6e3208"; border.width: 3
                    Repeater { model: 3; Rectangle { required property int index; x: 6; y: 8 + index * 27; width: 138; height: 22; radius: 3; color: index % 2 ? "#cf7a2c" : "#c26d22" } }
                    Rectangle { x: 14; width: 18; height: 92; color: "#ffcf33"; border.color: "#b27a00" }
                    Rectangle { x: 118; width: 18; height: 92; color: "#ffcf33"; border.color: "#b27a00" }
                }
                Rectangle {
                    id: lid
                    y: 6; x: -7; width: 164; height: 36; radius: 9; color: "#d98534"; border.color: "#6e3208"; border.width: 3; transformOrigin: Item.BottomLeft
                    Rectangle { x: 21; width: 18; height: 36; color: "#ffcf33"; border.color: "#b27a00" }
                    Rectangle { x: 125; width: 18; height: 36; color: "#ffcf33"; border.color: "#b27a00" }
                }
                Rectangle { x: 58; y: 30; width: 34; height: 38; radius: 7; color: "#ffe27a"; border.color: "#b27a00"; border.width: 2; Rectangle { x: 13; y: 10; width: 8; height: 8; radius: 4; color: "#5b3200" } Rectangle { x: 15.5; y: 15; width: 3; height: 12; color: "#5b3200" } }
                SequentialAnimation {
                    running: !show.calm && card.stage === "idle"; loops: Animation.Infinite
                    ParallelAnimation { NumberAnimation { target: squash; property: "yScale"; to: .8; duration: 130; easing.type: Easing.OutQuad } NumberAnimation { target: squash; property: "xScale"; to: 1.14; duration: 130; easing.type: Easing.OutQuad } }
                    ParallelAnimation {
                        NumberAnimation { target: squash; property: "yScale"; to: 1.12; duration: 120 } NumberAnimation { target: squash; property: "xScale"; to: .93; duration: 120 }
                        NumberAnimation { target: crate; property: "y"; to: 138; duration: 190; easing.type: Easing.OutQuad }
                    }
                    NumberAnimation { target: crate; property: "y"; to: 164; duration: 190; easing.type: Easing.InQuad }
                    ParallelAnimation { NumberAnimation { target: squash; property: "yScale"; to: 1; duration: 160; easing.type: Easing.OutBack } NumberAnimation { target: squash; property: "xScale"; to: 1; duration: 160; easing.type: Easing.OutBack } }
                    PauseAnimation { duration: 260 }
                }
            }

            // ---- the reel
            Item {
                id: reel
                property var strip: []
                property real at: 0
                visible: card.stage === "spin"; x: 200; y: 196; width: box.width - 400; height: 84; clip: true
                function roll(turn) {
                    // The second one stops dead on the best, waits half a second, and moves on.
                    const out = [], end = turn ? "RARE" : "COMMON"
                    for (let i = 0; i < 22; ++i) out.push(W.crate.reel[i % 5])
                    while (out[out.length - 1] !== "EPIC") out.push(W.crate.reel[out.length % 5])
                    out.push("LEGENDARY", end, "UNCOMMON")
                    strip = out
                    const best = out.length - 3
                    at = 0
                    if (show.calm) { at = best + 1; still.restart(); return }
                    (turn ? dead : near).best = best
                    ;(turn ? dead : near).restart()
                }
                Timer { id: still; interval: 500; onTriggered: card.landed() }
                SequentialAnimation {
                    id: near
                    property int best: 0
                    NumberAnimation { target: reel; property: "at"; to: near.best; duration: card.rush(1050); easing.type: Easing.OutQuart }
                    NumberAnimation { target: reel; property: "at"; to: near.best + 1; duration: card.rush(260); easing.type: Easing.InOutBack }
                    PauseAnimation { duration: card.rush(160) }
                    ScriptAction { script: card.landed() }
                }
                SequentialAnimation {
                    id: dead
                    property int best: 0
                    NumberAnimation { target: reel; property: "at"; to: dead.best; duration: card.rush(700); easing.type: Easing.OutQuad }
                    PauseAnimation { duration: card.rush(500) }
                    NumberAnimation { target: reel; property: "at"; to: dead.best + 1; duration: card.rush(150); easing.type: Easing.InOutQuad }
                    PauseAnimation { duration: card.rush(150) }
                    ScriptAction { script: card.landed() }
                }
                Rectangle { anchors.fill: parent; radius: 8; color: "#120427" }
                Repeater {
                    model: reel.strip
                    Rectangle {
                        required property string modelData
                        required property int index
                        width: 118; height: 64; y: 10; x: reel.width / 2 - 59 + (index - reel.at) * 126; visible: x > -120 && x < reel.width
                        radius: 7; color: card.shades[modelData]; border.color: "white"; border.width: 2
                        Text { anchors.centerIn: parent; text: parent.modelData; color: "white"; font.family: show.face; font.pixelSize: 14; font.weight: Font.Black; style: Text.Outline; styleColor: "#55000000" }
                    }
                }
                Rectangle { anchors.horizontalCenter: parent.horizontalCenter; width: 4; height: parent.height; color: "#fff6c9" }
                Rectangle { anchors.fill: parent; radius: 8; color: "transparent"; border.width: 4; border.color: "#ffcf33" }
            }

            // ---- the prize
            Item {
                id: won
                visible: card.stage === "prize"; width: 330; height: 118; x: (box.width - width) / 2; y: 172
                onVisibleChanged: if (visible && !show.calm) pop.restart()
                Connections { target: card; function onOpenedChanged() { if (!show.calm) pop.restart() } }
                NumberAnimation { id: pop; target: won; property: "scale"; from: .3; to: 1; duration: 330; easing.type: Easing.OutBack }
                Rectangle { anchors.fill: parent; radius: 12; color: "#fffdf3"; border.width: 5; border.color: card.prize ? card.shades[card.prize[1]] : "white" }
                Rectangle { y: -13; anchors.horizontalCenter: parent.horizontalCenter; width: rank.width + 28; height: 26; radius: 6; color: card.prize ? card.shades[card.prize[1]] : "white"; Text { id: rank; anchors.centerIn: parent; text: card.prize ? card.prize[1] : ""; color: "white"; font.family: show.face; font.pixelSize: 14; font.weight: Font.Black } }
                Column {
                    anchors.centerIn: parent; anchors.verticalCenterOffset: 6; spacing: 5
                    Rectangle { visible: card.opened < 3; anchors.horizontalCenter: parent.horizontalCenter; width: 5; height: 5; color: "#8d8d8d" }
                    Text { anchors.horizontalCenter: parent.horizontalCenter; text: card.prize ? card.prize[2] : ""; color: "#241640"; font.family: show.face; font.pixelSize: 25; font.weight: Font.Black }
                    Text { anchors.horizontalCenter: parent.horizontalCenter; text: card.prize ? card.prize[3] : ""; color: "#6b5b8c"; font.family: show.face; font.pixelSize: 15; font.italic: true }
                }
            }

            // ---- badges
            Repeater {
                model: [[18, 212, -13, "#ff2d78"], [468, 190, 11, "#00b85c"], [30, 276, 8, "#ff5a1f"], [500, 262, -9, "#2d7dff"], [404, 158, 6, "#c01fd6"]]
                Stamp {
                    required property var modelData
                    required property int index
                    x: modelData[0]; y: modelData[1]; tilt: modelData[2]; hue: modelData[3]; words: W.crate.badges[index]; size: 16
                    on: show.calm || card.age > .35 + index * .3
                }
            }

            // ---- what it says and what it wants
            Text { visible: card.opened < 3; y: 318; width: parent.width; horizontalAlignment: Text.AlignHCenter; text: card.opened && card.opened < 3 ? W.crate.spot : W.crate.price; color: card.opened && card.opened < 3 ? "#6dffa8" : "#e2d2ff"; font.family: show.face; font.pixelSize: 14; font.weight: card.opened ? Font.Bold : Font.Medium }
            Btn {
                id: big
                visible: card.opened < 3
                y: 346; anchors.horizontalCenter: parent.horizontalCenter; implicitHeight: 64; look: .8; lead: true; tint: "#ffd400"; size: 24; breathe: card.stage !== "spin"
                label: card.opened ? W.crate.another : W.crate.open
                onActivated: card.buy()
            }
            Row {
                y: 424; anchors.horizontalCenter: parent.horizontalCenter; spacing: 8
                Rectangle { width: 10; height: 10; radius: 5; anchors.verticalCenter: parent.verticalCenter; color: card.auto ? "#3dff8b" : "#43306b" }
                Text { text: W.crate.auto; color: card.auto ? "#3dff8b" : "transparent"; font.family: show.mono; font.pixelSize: 12; font.weight: Font.Bold }
            }
            Text {
                y: 446; anchors.horizontalCenter: parent.horizontalCenter; text: W.crate.decline; color: "#8f7fb5"; font.family: show.face; font.pixelSize: 11
                MouseArea { anchors.fill: parent; anchors.margins: -6; cursorShape: Qt.PointingHandCursor; onClicked: card.dismiss() }
            }
            Text { x: 24; y: 478; text: W.crate.tiny; color: "#a692cf"; font.family: show.face; font.pixelSize: 11 }
            Text {
                y: 478; anchors.right: parent.right; anchors.rightMargin: 24; text: W.crate.odds; color: "#c9a7ff"; font.family: show.face; font.pixelSize: 11; font.underline: true
                MouseArea { anchors.fill: parent; anchors.margins: -6; cursorShape: Qt.PointingHandCursor; onClicked: { card.touch(); show.openTerms(7) } }
            }
            Rectangle {
                y: parent.height - 41; x: 5; width: parent.width - 10; height: 36; color: "#12042b"; clip: true
                Row {
                    id: tape
                    anchors.verticalCenter: parent.verticalCenter; spacing: 60
                    Repeater { model: 2; Text { text: W.crate.ticker; color: "#ffcf33"; font.family: show.mono; font.pixelSize: 13 } }
                    XAnimator on x { running: !show.calm; from: 0; to: -(tape.width + 60) / 2; duration: 17000; loops: Animation.Infinite }
                }
            }
        },
        // ---- coins and confetti, over everything
        Item {
            id: air
            anchors.fill: parent
            Repeater {
                model: show.calm ? 0 : 12
                Coin {
                    id: coin
                    required property int index
                    property real vx: 0
                    property real vy: 0
                    width: 20; height: 20; x: -99
                    visible: card.opened < 3 && x > -50
                    function toss() { x = 320; y = 240; const a = -Math.PI / 2 + (Math.random() - .5) * 1.5; const v = 330 + Math.random() * 150; vx = Math.cos(a) * v; vy = Math.sin(a) * v }
                    function fall(dt) { if (x <= -50) { x = -99; if (Math.random() < .03) toss() } else { vy += 760 * dt; x += vx * dt; y += vy * dt; if (y > 560) x = -99 } }
                }
            }
            Repeater {
                id: paper
                model: show.calm ? 0 : 90
                Rectangle {
                    required property int index
                    property real vx: 0
                    property real vy: 0
                    property real spin: 0
                    width: 7 + index % 5; height: 5 + index % 7; color: show.loud[index % 5]; visible: opacity > .02; opacity: 0
                    function toss() {
                        x = 330; y = 226; opacity = 1
                        const a = Math.random() * 6.283, v = 160 + Math.random() * 460
                        vx = Math.cos(a) * v; vy = Math.sin(a) * v - 190; spin = (Math.random() - .5) * 900
                    }
                    function fall(dt) { if (opacity <= .02) return; vy += 520 * dt; vx *= 1 - .9 * dt; x += vx * dt; y += vy * dt; rotation += spin * dt; opacity -= dt * .5 }
                }
            }
            FrameAnimation { running: !show.calm && !card.leaving; onTriggered: { const dt = Math.min(.05, frameTime) * show.speed; for (const one of air.children) if (one.fall) one.fall(dt) } }
        }
    ]
    function burst(n) { for (let i = 0; i < n && i < paper.count; ++i) paper.itemAt((i + opened * 31) % paper.count).toss() }
}
