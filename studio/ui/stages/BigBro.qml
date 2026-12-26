import QtQuick
import "../adaptive" as A

// Golden Era at t=12. The 280 × 56 glass includes 22 × 16 glow margins.
// Studio has saved preferences, never live mic state. Both examples are
// static, even during a save and when the wake preference is on.
Item {
    id: stage
    property var panel: null
    readonly property bool small: height < 300
    readonly property bool tall: height >= 460
    readonly property string ref: panel?.shown?.ref || ""
    readonly property var field: panel?.fields[ref] || ({})
    readonly property bool tool: field.type === "action" || ref === "copies.check_every_file"
    readonly property string wakeError: panel?.problem("bigbro.hey_bro") || ""
    // The saved phrase, or the one just sent while its save is on the way.
    readonly property string phrase: String(panel?.value("bigbro.wake_phrase") || "Hey Bro")
    readonly property bool naming: ref === "bigbro.wake_phrase"
    readonly property bool deaf: wakeError.endsWith("needs the full speech kit.")

    // The writer rejects this before saving. The switch says why, and the stage
    // has the button: Big Bro's own window offers the full speech kit.
    onWakeErrorChanged: if (wakeError) Qt.callLater(explainWakeError)
    function explainWakeError() {
        if (wakeError.endsWith("To get it: bro get the full speech kit")) {
            const owner = panel.resolve("bigbro.hey_bro")
            panel.app.mark(owner.page, owner.option, "To hear “" + phrase + "”, Big Bro needs the full speech kit.")
            panel.reveal("bigbro.hey_bro")
        }
    }

    readonly property string tip: {
        if (tool) return field.help || ""
        if (naming) return "Say it, then ask when Mic on appears. Super+B still works."
        if (panel?.unread) return "Choose “Try again” to read your saved settings."
        if (small) return "Big Bro talks and listens"
        return !panel?.fields["bigbro.t3_aloud"] ? "The microphone indicators below are examples. Your choices are saved as you go."
                     : "To read T3 messages, Big Bro needs T3 Code running and the local voice kit. Calls and microphone use pause announcements."
    }

    A.Prism {
        anchors.fill: parent; beam: true; edge: "#4de6ef"; side: "#aa85ff"; calm: stage.panel?.app.calm ?? true
        rays: stage.small ? .3 : 1
        answer: [stage.panel?.last, stage.panel?.value(stage.panel.last)].join()
    }
    Column {
        width: Math.min(620,parent.width-24)
        anchors.horizontalCenter: parent.horizontalCenter
        y: Math.round((stage.height-height)*(stage.tall ? .35 : .5))
        spacing: stage.small ? 3 : stage.tall ? 24 : 9

        Item {
            width: parent.width
            height: stage.small ? 72 : 88
            Canvas {
                anchors.centerIn: parent
                width: parent.width; height: 88
                onWidthChanged: requestPaint()
                onPaint: {
                    const c=getContext("2d")
                    c.reset()
                    // Keep the bevel clear. Two fine channels leave each end,
                    // catching the light again where the glass changes angle.
                    for (const side of [-1,1]) {
                        c.save()
                        c.translate(width/2,height/2)
                        c.scale(side,1)
                        const tint=side<0 ? "#ff8b6c" : "#a38aff"
                        c.save()
                        c.scale(1,.44)
                        const wash=c.createRadialGradient(124,0,0,124,0,98)
                        wash.addColorStop(0,Qt.alpha(tint,.21))
                        wash.addColorStop(1,Qt.alpha(tint,0))
                        c.fillStyle=wash
                        c.fillRect(24,-100,200,200)
                        c.restore()
                        const line=c.createLinearGradient(140,0,width/2,0)
                        line.addColorStop(0,Qt.alpha(tint,.85))
                        line.addColorStop(1,Qt.alpha(tint,0))
                        c.strokeStyle=line
                        for (const sign of [-1,1]) {
                            c.beginPath()
                            c.moveTo(137,sign*15.5)
                            c.lineTo(162,sign*15.5)
                            c.lineTo(177,sign*.5)
                            c.lineTo(width/2,sign*.5)
                            c.stroke()
                        }
                        c.translate(177,0)
                        c.rotate(Math.PI/4)
                        c.fillStyle=tint
                        c.fillRect(-3,-3,6,6)
                        c.fillStyle="#fff4eb"
                        c.fillRect(-1.5,-1.5,3,3)
                        c.restore()
                    }
                }
            }
            Image {
                anchors.centerIn: parent
                width: 324; height: 88
                source: stage.panel ? stage.panel.app.localUrl(stage.panel.app.rootPath + "/" + stage.panel.layout.poster) : ""
            }
        }
        A.Label {
            visible: !stage.small || stage.tool || stage.naming
            width: parent.width
            text: stage.naming ? "“" + stage.phrase + "”" : stage.tool ? stage.field.label || "" : "Big Bro talks and listens"
            elide: Text.ElideRight
            font.pixelSize: stage.naming ? (stage.small ? 22 : 30) : stage.small ? 18 : 25
            font.weight: Font.DemiBold
            horizontalAlignment: Text.AlignHCenter
        }
        Item {
            anchors.horizontalCenter: parent.horizontalCenter
            width: Math.min(parent.width,stage.small ? 520 : 500)
            // Reserve a stable position for the mic key. Tool descriptions
            // can use the full space below the crystal, even on a thin split.
            height: Math.max(advice.implicitHeight,stage.tool ? 0 : stage.small ? 16 : stage.tall ? 62 : 58)
            A.Label {
                id: advice
                width: parent.width
                anchors.verticalCenter: parent.verticalCenter
                text: stage.tip
                horizontalAlignment: Text.AlignHCenter
                wrapMode: Text.Wrap
                font.pixelSize: stage.small ? 13 : stage.tall ? 16 : 15
                fontSizeMode: Text.FixedSize
                color: "#c6dceb"
            }
        }

        Column {
            visible: !stage.tool
            width: parent.width
            spacing: stage.small ? 2 : 7
            A.Label {
                width: parent.width
                text: "What the mic indicators mean"
                horizontalAlignment: Text.AlignHCenter
                color: "#86e4f0"
                font.pixelSize: stage.small ? 12 : 14
                font.weight: Font.DemiBold
            }
            // Top Shelf’s heybro.luau uses a 6 px dot on a 16 px Tabler mic.
            // talk.py also pulses this dot for explicit taps and holds.
            Row {
                anchors.horizontalCenter: parent.horizontalCenter
                spacing: stage.small ? 8 : 12
                height: stage.small ? 26 : 36
                Image {
                    width: parent.height; height: width
                    source: stage.panel ? stage.panel.app.localUrl(stage.panel.app.rootPath + "/bigbro/customize/mic.svg") : ""
                    Rectangle {
                        width: parent.width * 6/16; height: width; radius: width/2
                        anchors.right: parent.right; color: "#59edf2"
                    }
                }
                A.Label {
                    height: parent.height
                    text: "Top Shelf dot" + (stage.small ? " · " : "\n") + "Wake phrase or request"
                    font.pixelSize: stage.small ? 12 : 14
                }
                Rectangle { width: 1; height: parent.height; color: "#43647a" }
                // Dashboard.qml shows this amber label inside the ask bar.
                Rectangle {
                    height: parent.height; width: chip.implicitWidth + (stage.small ? 16 : 26)
                    radius: height/2; color: "#161a22"; border.color: chip.color
                    A.Label {
                        id: chip
                        anchors.centerIn: parent
                        text: "●  Mic on"; color: "#ffc26a"
                        font.pixelSize: stage.small ? 13 : 15; font.bold: true
                    }
                }
                A.Label {
                    height: parent.height
                    text: stage.small ? "Big Bro · Ask now" : "Big Bro\nAsk now"
                    font.pixelSize: stage.small ? 12 : 14
                }
            }
        }

        A.Chip {
            visible: !stage.tool && stage.deaf
            anchors.horizontalCenter: parent.horizontalCenter
            text: "Get the full speech kit"; primary: true; accent: "#4de6ef"
            onClicked: stage.panel.host.launch(["bigbro","kit"])
        }
        Row {
            visible: !stage.tool && !stage.deaf
            width: Math.min(parent.width,510)
            anchors.horizontalCenter: parent.horizontalCenter
            spacing: 12
            Rectangle {
                id: shortcut
                anchors.verticalCenter: parent.verticalCenter
                width: key.implicitWidth+20; height: stage.small ? 26 : 34
                color: "#112c40"; border.color: "#549fbc"; radius: 6
                A.Label {
                    id: key
                    anchors.centerIn: parent
                    text: "Super+B"; font.pixelSize: stage.small ? 14 : 16
                    color: "#b9f7ff"; font.weight: Font.Bold
                }
            }
            A.Label {
                width: parent.width-shortcut.width-parent.spacing
                text: "Tap to open Big Bro. With the full speech kit, he starts listening. Pause to send, or hold the shortcut and let go to send."
                color: "#d2e7f5"
                wrapMode: Text.Wrap; fontSizeMode: Text.FixedSize
                font.pixelSize: stage.small ? 13 : 15
            }
        }
    }
}
