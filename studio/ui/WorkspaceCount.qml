import QtQuick

// A schematic only. Never query a workspace or display people's real windows.
Item {
    id: scene
    required property var studio
    required property int readyCount
    required property int capacity
    readonly property int gap: Math.round(width * 0.024)
    readonly property int tileWidth: Math.floor((width - 4 * gap) / 5)
    readonly property int tileHeight: Math.floor(tileWidth * 0.82)
    readonly property color endColor: studio.palette.accent2 || studio.accent
    Column {
        anchors.centerIn: parent
        spacing: scene.gap * 1.45
        Row {
            anchors.horizontalCenter: parent.horizontalCenter
            spacing: 8
            Text {
                id: number
                Accessible.ignored: true
                text: scene.readyCount
                font.family: scene.studio.face
                font.bold: true
                font.pixelSize: Math.max(28, scene.tileWidth * 0.36)
                color: scene.studio.accent
            }
            Text {
                anchors.baseline: number.baseline
                Accessible.role: Accessible.StaticText
                Accessible.name: scene.readyCount + " " + text
                text: scene.readyCount === 1 ? "desktop" : "desktops"
                font.family: scene.studio.face
                font.pixelSize: Math.max(15, scene.tileWidth * 0.18)
                color: scene.studio.ink
            }
        }
        Grid {
            spacing: scene.gap
            columns: 5
            Repeater {
                model: scene.capacity
                Item {
                    id: card
                    required property int index
                    readonly property bool ready: index < scene.readyCount
                    readonly property color tint: Qt.tint(scene.studio.accent,
                        Qt.alpha(scene.endColor, index / Math.max(1, scene.capacity - 1)))
                    width: scene.tileWidth
                    height: scene.tileHeight
                    Canvas {
                        anchors.fill: parent
                        anchors.margins: -5
                        property color edge: card.ready ? card.tint : scene.studio.dim
                        property color base: scene.studio.base
                        onEdgeChanged: requestPaint()
                        onBaseChanged: requestPaint()
                        onWidthChanged: requestPaint()
                        onHeightChanged: requestPaint()
                        onPaint: {
                            const c = getContext("2d");
                            c.reset();
                            c.translate(5, 5);
                            c.scale(card.width / 120, card.height / 98);
                            c.beginPath();
                            c.moveTo(0, 12); c.lineTo(12, 0); c.lineTo(120, 0);
                            c.lineTo(120, 86); c.lineTo(108, 98); c.lineTo(0, 98);
                            c.closePath();
                            function rim(width, opacity) {
                                c.strokeStyle = Qt.alpha(edge, opacity);
                                c.lineWidth = width;
                                c.stroke();
                            }
                            if (!card.ready) {
                                rim(1.6, 0.38);
                                return;
                            }
                            rim(9, 0.045); rim(5, 0.11); rim(2, 0.92);
                            const pane = c.createLinearGradient(0, 0, 63, 110);
                            pane.addColorStop(0, Qt.tint(base, Qt.alpha(edge, 0.42)));
                            pane.addColorStop(0.46, Qt.tint(base, Qt.alpha(edge, 0.12)));
                            pane.addColorStop(1, Qt.tint(base, Qt.alpha(edge, 0.26)));
                            c.fillStyle = pane;
                            c.fill();
                            c.clip();
                            c.fillStyle = Qt.alpha(edge, 0.12);
                            c.beginPath();
                            c.moveTo(0, 0); c.lineTo(110, 0); c.lineTo(0, 58);
                            c.fill();
                            c.fillStyle = edge;
                            c.fillRect(15, 0, 42, 2);
                            c.fillRect(72, 96, 34, 2);
                            for (let i = 0; i < 3; ++i)
                                c.fillRect(90 + 7*i, 14, 4, 4);
                            // Two rows of tiny windows, with different tiling layouts.
                            function windowPane(x, w, kind) {
                                c.save();
                                c.translate(x, 34);
                                c.fillStyle = Qt.alpha(base, 0.87);
                                c.fillRect(0, 0, w, 52);
                                c.fillStyle = edge;
                                c.fillRect(0, 0, w, 4);
                                c.translate(w / 2, 28);
                                c.scale(Math.min(1, w / 54), Math.min(1, w / 54));
                                c.strokeStyle = edge;
                                c.lineWidth = 3;
                                switch (kind % 5) {
                                case 0: // Terminal
                                    c.beginPath();
                                    c.moveTo(-15,-9); c.lineTo(-5,0); c.lineTo(-15,9);
                                    c.stroke();
                                    c.fillRect(0, 7, 15, 3);
                                    break;
                                case 1: // Notes
                                    for (let i = 0; i < 4; ++i)
                                        c.fillRect(-17, -12 + i*7, [20,34,29,13][i], 3);
                                    break;
                                case 2: // Photo
                                    c.beginPath();
                                    c.moveTo(-20,11); c.lineTo(-5,-8); c.lineTo(4,3);
                                    c.lineTo(10,-3); c.lineTo(20,11);
                                    c.fill();
                                    c.beginPath(); c.arc(11,-10,4,0,2*Math.PI); c.fill();
                                    break;
                                case 3: // Sound
                                    [9,19,12,30,22,10,16].forEach((h,i) => c.fillRect(i*6-20,-h/2,4,h));
                                    break;
                                case 4: // Folder
                                    c.fillRect(-17,-8,34,21);
                                    c.fillRect(-17,-12,14,5);
                                    break;
                                }
                                c.restore();
                            }
                            if (card.index % 2) {
                                windowPane(10, 46, card.index);
                                windowPane(62, 48, card.index + 3);
                            } else {
                                windowPane(10, 100, card.index);
                            }
                        }
                    }
                    Text {
                        Accessible.ignored: true
                        x: card.ready ? card.width * 0.09 : (card.width - width) / 2
                        y: card.ready ? (card.height * 0.34 - height) / 2 : (card.height - height) / 2
                        font.family: scene.studio.face
                        font.pixelSize: Math.round(card.width * 0.18)
                        font.bold: true
                        color: card.ready ? scene.studio.ink : scene.studio.dim
                        text: card.index + 1
                    }
                }
            }
        }
    }
}
