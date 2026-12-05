import QtQuick
import Quickshell
import Quickshell.Wayland
import qs

// Walk Through: the film's overlay. One layer over the live desktop that draws the letterbox, the spotlight, the
// captions, the town map, the anatomy card, peeks and title cards. Clicks pass through (input mask) except on
// its own buttons. The director (`bro tutorial`, Python) owns the clock and the real apps; it says what to show.
ShellRoot {
    id: root
    property var chapter: ({})
    property string stage: ""
    property var lay: ({ lb: 120, map: [0, 0, 0, 0], app: [0, 0, 0, 0], card: [0, 0, 0, 0] })
    property var mapData: null
    property var beat: ({})
    property string phase: ""
    property bool paused: false
    property var peekData: null
    property real lingerStart: 0
    property real lingerSecs: 0

    function rectOf(a) { return a && a.length === 4 ? Qt.rect(a[0], a[1], a[2], a[3]) : Qt.rect(0, 0, 0, 0); }
    readonly property rect appRect: rectOf(beat.rect && beat.rect[2] > 0 ? beat.rect : lay.app)
    readonly property bool cinema: phase === "linger" || phase === "card" || phase === "end"
    readonly property bool cardUp: phase === "card" || phase === "end"

    Connections {
        target: Bridge
        function onMessage(m) {
            if (m.ev === "hello") {
                if (m.palette) Theme.pal = m.palette;
                Theme.less = !!m.less;
                Theme.big = !!m.big;
            } else if (m.ev === "setup") {
                root.chapter = m.chapter || {};
                root.stage = m.stage || "";
                root.lay = m.layout || root.lay;
                root.mapData = m.map || null;
                root.peekData = null;
            } else if (m.ev === "beat") {
                root.beat = m;
                root.phase = m.phase;
                root.peekData = m.phase === "linger" ? m.peek : null;
                root.lingerSecs = (m.phase === "linger" || m.phase === "card" || m.phase === "turn" || m.phase === "end") ? (m.seconds || 0) : 0;
                root.lingerStart = Date.now();
                root.paused = false;
            } else if (m.ev === "pause") {
                root.paused = !!m.on;
            } else if (m.ev === "peek") {
                root.peekData = m.peek;
            } else if (m.ev === "bye") {
                Qt.quit();
            }
        }
    }

    PanelWindow {
        id: win
        color: "transparent"
        anchors { top: true; bottom: true; left: true; right: true }
        exclusionMode: ExclusionMode.Ignore
        WlrLayershell.layer: WlrLayer.Overlay
        WlrLayershell.namespace: "bro-tutorial"
        WlrLayershell.keyboardFocus: root.phase === "turn" ? WlrKeyboardFocus.None : WlrKeyboardFocus.Exclusive
        screen: {
            var want = Quickshell.env("WALK_MONITOR") || "";
            for (var i = 0; i < Quickshell.screens.length; i++)
                if (Quickshell.screens[i].name === want) return Quickshell.screens[i];
            return Quickshell.screens[0];
        }
        mask: Region {
            item: controls
            Region { item: endHit }
        }
        Component.onCompleted: readyTimer.start()
        Timer { id: readyTimer; interval: 60; onTriggered: Bridge.send({ ev: "ready", w: scene.width, h: scene.height }) }

        Item {
            id: scene
            anchors.fill: parent
            focus: true
            // the type scale: the same number as director.type_scale() (a 1920x1080 panel at 1.5 = 720 logical rows)
            readonly property real k: Math.max(0.62, Math.min(1.6, height / 1080)) * Theme.ts

            Keys.onPressed: function (e) {
                var end = root.phase === "end";
                if (e.key === Qt.Key_Space) Bridge.key("pause");
                else if (e.key === Qt.Key_Right || e.key === Qt.Key_N || e.key === Qt.Key_PageDown) Bridge.key("next");
                else if (e.key === Qt.Key_Left || e.key === Qt.Key_P || e.key === Qt.Key_PageUp) Bridge.key("back");
                else if (e.key === Qt.Key_Return || e.key === Qt.Key_Enter) Bridge.key(end ? "continue" : "next");
                else if (e.key === Qt.Key_Escape || e.key === Qt.Key_Q) Bridge.key(end ? "done" : "quit");
                else return;
                e.accepted = true;
            }

            // ---------------------------------------------------- the spotlight (darkens the real desktop)
            Spotlight {
                id: spot
                anchors.fill: parent
                tint: Qt.darker(Theme.bg, 1.6)
                hole: {
                    if (root.cardUp || !root.stage) return Qt.rect(0, 0, 0, 0);
                    var f = root.beat.focus;
                    if (f === "map" && root.stage === "files") return root.rectOf(root.lay.map);
                    if (f === "places") return Qt.rect(root.appRect.x, root.appRect.y + 44 * scene.k, Math.min(240 * scene.k, root.appRect.width * 0.24), root.appRect.height - 44 * scene.k);
                    return root.appRect;
                }
                strength: root.cardUp ? 0.88 : (root.phase === "linger" ? 0.66 : (root.phase === "turn" ? 0.5 : (root.phase === "act" ? 0.34 : 0)))
                corner: root.cinema ? 0.55 : (root.phase ? 0.25 : 0)
                feather: 70 * scene.k
            }

            // ---------------------------------------------------- the town (chapter 1)
            TownMap {
                id: town
                x: root.lay.map[0]; y: root.lay.map[1]; width: root.lay.map[2]; height: root.lay.map[3]
                mapData: root.mapData
                shown: root.stage === "files" && !!root.mapData && !root.cardUp
                focusId: root.beat.map || "*"
                opacity: shown ? (root.beat.focus === "map" || root.phase === "act" || root.phase === "turn" ? 1 : 0.9) : 0
            }

            // ---------------------------------------------------- the anatomy card (chapters 2 and 3)
            Anatomy {
                id: anatomy
                x: root.lay.card ? root.lay.card[0] : 0; y: root.lay.card ? root.lay.card[1] : 0
                width: root.lay.card ? root.lay.card[2] : 0; height: root.lay.card ? root.lay.card[3] : 0
                visible: root.stage === "terminal"
                shown: root.stage === "terminal" && !root.cardUp && (root.beat.anatomy || []).length > 0
                parts: root.beat.anatomy || []
                line: root.beat.line || ""
                badge: root.beat.badge || ""
                bro: root.beat.bro || ""
                section: root.beat.section || ""
            }

            // ---------------------------------------------------- a look inside a file
            Peek {
                id: peek
                info: root.peekData
                x: root.appRect.x + root.appRect.width - width - 24 * scene.k
                y: root.appRect.y + root.appRect.height - height - 24 * scene.k
            }

            // ---------------------------------------------------- the bars
            Letterbox {
                id: bars
                anchors.fill: parent
                // exactly director.bar_height(): the windows are laid out around it, so it never grows
                barSize: root.lay.lb || 120
                amount: root.cinema ? 1 : 0
            }

            // top bar: where we are
            Item {
                id: topbar
                width: parent.width; height: bars.h
                opacity: bars.amount
                visible: opacity > 0.01
                Row {
                    x: (root.lay.app ? Math.min(root.lay.app[0], root.lay.map ? root.lay.map[0] || 9999 : 9999) : 40)
                    anchors.verticalCenter: parent.verticalCenter
                    spacing: 16 * scene.k
                    Text {
                        text: (root.chapter.title || "").toUpperCase()
                        color: Theme.accent
                        font.family: Theme.fontHud; font.pixelSize: 16 * scene.k; font.letterSpacing: 5 * scene.k
                    }
                    Text {
                        visible: !!root.beat.section && root.stage === "terminal"
                        text: "·  " + (root.beat.section || "")
                        color: Theme.label
                        font.family: Theme.fontHud; font.pixelSize: 16 * scene.k; font.letterSpacing: 2 * scene.k
                    }
                    Text {
                        visible: root.paused
                        text: "❚❚ PAUSED"
                        color: Theme.warn
                        font.family: Theme.fontHud; font.pixelSize: 16 * scene.k; font.letterSpacing: 3 * scene.k
                    }
                }
                Text {
                    anchors.right: parent.right; anchors.rightMargin: 40 * scene.k
                    anchors.verticalCenter: parent.verticalCenter
                    width: Math.min(implicitWidth, parent.width * 0.45)
                    elide: Text.ElideLeft
                    text: root.cardUp ? (root.chapter.kicker || "") : (root.beat.code || "")
                    color: root.cardUp ? Theme.label : Theme.good
                    font.family: root.cardUp ? Theme.fontHud : Theme.fontMono
                    font.bold: !root.cardUp
                    font.pixelSize: (root.cardUp ? 15 : 20) * scene.k
                    font.letterSpacing: root.cardUp ? 3 * scene.k : 0
                }
                // progress through the chapter
                Rectangle {
                    y: parent.height - 1.5; height: 1.5
                    width: parent.width * Math.min(1, ((root.beat.i || 0) + 1) / Math.max(1, root.beat.n || 1))
                    color: Theme.hot; opacity: 0.55
                    Behavior on width { NumberAnimation { duration: 400 } }
                }
            }

            // bottom bar: the subtitles and the controls
            Item {
                id: botbar
                y: parent.height - bars.h
                width: parent.width; height: bars.h
                opacity: root.phase === "linger" ? 1 : 0
                visible: opacity > 0.01
                Behavior on opacity { NumberAnimation { duration: Theme.fade } }
                // one title line and two body lines, inside the bar; long words shrink (to 75%), never spill
                Column {
                    id: sub
                    x: topbar.children[0].x
                    anchors.verticalCenter: parent.verticalCenter
                    width: parent.width - x - controls.width - 60 * scene.k
                    spacing: 6 * scene.k
                    Text {
                        width: parent.width
                        height: Math.ceil(30 * scene.k * 1.25)
                        text: root.beat.title || ""
                        color: Theme.hot
                        font.family: Theme.fontHud; font.pixelSize: 30 * scene.k
                        fontSizeMode: Text.HorizontalFit; minimumPixelSize: Math.round(22 * scene.k)
                        elide: Text.ElideRight
                        verticalAlignment: Text.AlignVCenter
                    }
                    Text {
                        width: parent.width
                        height: Math.ceil(20 * scene.k * 1.3 * 2)
                        text: root.beat.body || ""
                        visible: text.length > 0
                        color: Theme.alpha(Theme.fg, 0.93)
                        font.family: Theme.fontUi; font.pixelSize: 20 * scene.k
                        fontSizeMode: Text.Fit; minimumPixelSize: Math.round(15 * scene.k)
                        lineHeight: 1.12
                        wrapMode: Text.WordWrap
                        maximumLineCount: 3
                        elide: Text.ElideRight
                        verticalAlignment: Text.AlignTop
                    }
                }
                // how long this stays (stops while paused)
                Rectangle {
                    id: clockBar
                    x: sub.x; y: parent.height - 10 * scene.k; height: 2
                    color: Theme.alpha(Theme.accent, 0.7)
                    property real frac: 1
                    width: (parent.width - sub.x - 40 * scene.k) * frac
                }
            }
            Timer {
                interval: 50; repeat: true
                running: root.lingerSecs > 0
                property real acc: 0
                onTriggered: {
                    if (root.paused) { root.lingerStart += interval; return; }
                    var f = 1 - (Date.now() - root.lingerStart) / (root.lingerSecs * 1000);
                    clockBar.frac = Math.max(0, f);
                    turnBar.frac = Math.max(0, f);
                }
            }

            // the controls, always there
            Row {
                id: controls
                anchors.right: parent.right; anchors.rightMargin: 36 * scene.k
                anchors.bottom: parent.bottom; anchors.bottomMargin: Math.max(18 * scene.k, (bars.h - height) / 2)
                spacing: 8 * scene.k
                opacity: root.phase === "" ? 0 : (root.cinema ? 0.95 : 0.55)
                Behavior on opacity { NumberAnimation { duration: Theme.fade } }
                Repeater {
                    model: [{ k: "back", t: "◀" }, { k: "pause", t: root.paused ? "▶" : "❚❚" }, { k: "next", t: "▶▶" }, { k: "quit", t: "✕" }]
                    delegate: Item {
                        required property var modelData
                        width: 46 * scene.k; height: 40 * scene.k
                        Chamfer {
                            anchors.fill: parent; cut: 10 * scene.k; inset: 3; edgeWidth: 1
                            fill: Theme.alpha(Theme.mix(Theme.bg, Theme.fg, ma.containsMouse ? 0.18 : 0.05), 0.9)
                        }
                        Text {
                            anchors.centerIn: parent
                            text: modelData.t
                            color: modelData.k === "quit" ? Theme.bad : Theme.hot
                            font.family: Theme.fontMono; font.pixelSize: 15 * scene.k; font.bold: true
                        }
                        MouseArea {
                            id: ma
                            anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor
                            onClicked: Bridge.key(root.phase === "end" && modelData.k === "quit" ? "done" : modelData.k)
                        }
                    }
                }
            }

            // ---------------------------------------------------- while it acts: a small chip, the frame open
            Item {
                id: chip
                readonly property bool active: root.phase === "act"
                anchors.horizontalCenter: parent.horizontalCenter
                y: parent.height - height - 26 * scene.k + (active ? 0 : 12)
                width: chipRow.implicitWidth + 44 * scene.k; height: 46 * scene.k
                opacity: active ? 1 : 0
                Behavior on opacity { NumberAnimation { duration: Theme.fade } }
                Behavior on y { enabled: !Theme.less; NumberAnimation { duration: Theme.fade } }
                Chamfer { anchors.fill: parent; cut: 12 * scene.k; inset: 4; fill: Theme.alpha(Theme.bg, 0.88) }
                Row {
                    id: chipRow
                    anchors.centerIn: parent
                    spacing: 12 * scene.k
                    Rectangle { width: 9 * scene.k; height: 9 * scene.k; rotation: 45; color: Theme.accent; anchors.verticalCenter: parent.verticalCenter }
                    Text {
                        text: root.beat.title || ""
                        color: Theme.hot
                        font.family: Theme.fontHud; font.pixelSize: 19 * scene.k
                        anchors.verticalCenter: parent.verticalCenter
                    }
                }
            }

            // ---------------------------------------------------- your turn
            Item {
                id: turn
                readonly property bool active: root.phase === "turn"
                anchors.horizontalCenter: parent.horizontalCenter
                y: parent.height - height - 30 * scene.k
                width: Math.min(parent.width * 0.6, 900 * scene.k); height: turnCol.implicitHeight + 48 * scene.k
                opacity: active ? 1 : 0
                visible: opacity > 0.01
                Behavior on opacity { NumberAnimation { duration: Theme.fade } }
                Chamfer { anchors.fill: parent; fill: Theme.alpha(Theme.bg, 0.92); edgeWidth: 2.2 }
                Column {
                    id: turnCol
                    x: 30 * scene.k; y: 24 * scene.k; width: parent.width - 60 * scene.k
                    spacing: 8 * scene.k
                    Text { text: "YOUR TURN"; color: Theme.warn; font.family: Theme.fontHud; font.pixelSize: 15 * scene.k; font.letterSpacing: 5 * scene.k }
                    Text { width: parent.width; text: (root.beat.title || "").replace(/^Your turn: /, ""); color: Theme.hot; font.family: Theme.fontHud; font.pixelSize: 30 * scene.k; wrapMode: Text.WordWrap }
                    Text { width: parent.width; text: root.beat.body || ""; color: Theme.alpha(Theme.fg, 0.9); font.family: Theme.fontUi; font.pixelSize: 19 * scene.k; wrapMode: Text.WordWrap }
                    Rectangle { id: turnBar; property real frac: 1; width: parent.width * frac; height: 2; color: Theme.warn }
                }
            }

            // ---------------------------------------------------- title cards
            TitleCard {
                id: card
                anchors.centerIn: parent
                anchors.verticalCenterOffset: -20 * scene.k
                shown: root.cardUp
                kicker: root.chapter.kicker || ""
                title: root.beat.title || ""
                body: root.beat.body || ""
                end: root.phase === "end"
                next: root.beat.next || null
                onKeepGoing: Bridge.key("continue")
                onDoneForNow: Bridge.key("done")
            }
            Item {
                id: endHit
                visible: root.phase === "end"
                x: card.x + card.buttonRow.x; y: card.y + card.buttonRow.y
                width: root.phase === "end" ? card.buttonRow.width : 0
                height: root.phase === "end" ? card.buttonRow.height : 0
            }
        }
    }
}
