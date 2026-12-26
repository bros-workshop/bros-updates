import QtQuick
import qs

// The director is the sole owner of selection, timing and navigation.
// All coordinates inside the stage are in a 1600 × 900 design space.
Rectangle {
    id: stage
    required property var info
    required property var beat
    required property var chapter
    required property bool paused
    required property bool plain
    required property bool voiceOn
    required property real remaining
    readonly property bool farewell: beat.phase === "end"
    readonly property bool bookend: intro || farewell
    readonly property bool intro: beat.phase === "card"
    readonly property bool turn: beat.phase === "turn"
    readonly property bool door: !intro && !info.panel && ["studio_open","toggles_open"].includes(beat.id)
    readonly property bool hands: info.panel === "keys"
    readonly property bool toggles: info.panel === "toggles"
    readonly property bool aside: door || toggles || beat.id === "keys_own"
    readonly property bool sides: info.panel === "sides"
    readonly property bool live: sides && beat.id !== "kickflip" && beat.id !== "kick_one"
    readonly property bool studio: info.panel === "studio"
    readonly property var decks: info.decks || []
    readonly property int choice: studio ? info.sel || 0 : 0
    readonly property var deck: decks[choice] || ({})
    readonly property int ms: Theme.less ? 0 : 440
    readonly property real zoom: Math.min(width / 1600, height / 900)
    color: live ? "transparent" : "#090916"
    Behavior on color { ColorAnimation { duration: stage.ms } }

    component Copy: Text {
        color: "white"
        font.family: Theme.fontUi
        font.pixelSize: 22 * Theme.ts
        textFormat: Text.PlainText
    }
    component Caption: Copy {
        color: Theme.accent
        font.family: Theme.fontHud
        font.pixelSize: 17 * Theme.ts
        font.weight: Font.DemiBold
        font.letterSpacing: 3
    }
    component Action: Item {
        id: button
        property string label
        property bool primary: false
        property bool confirm: false
        signal hit()
        width: title.implicitWidth + (primary ? 56 : 32)
        height: primary ? 60 : 46
        Chamfer {
            anchors.fill: parent
            cut: 10; doubleEdge: false
            edgeWidth: mouse.containsMouse || button.confirm ? 1.7 : 1
            opacity: button.primary || button.confirm || mouse.containsMouse ? 1 : .58
            fill: button.primary ? (mouse.containsMouse ? "white" : Theme.accent)
                : Theme.mix("#172033", Theme.accent, mouse.pressed ? .48 : mouse.containsMouse ? .28 : button.confirm ? .18 : .07)
        }
        Copy {
            id: title
            anchors.centerIn: parent
            text: button.label
            font.pixelSize: (button.primary ? 22 : 17) * Theme.ts
            font.weight: Font.DemiBold
            color: button.primary ? "#090f1c" : "#edf4ff"
        }
        MouseArea {
            id: mouse
            anchors.fill: parent
            hoverEnabled: true
            cursorShape: Qt.PointingHandCursor
            onClicked: button.hit()
        }
    }

    // Reuse two wallpaper planes. The previous image stays up until the new decode finishes.
    property bool front: false
    readonly property string wallpaper: deck.picture ? "file://" + deck.picture : ""
    onWallpaperChanged: {
        if (!wallpaper) return
        const plane = front ? back : fore
        plane.source = wallpaper
        if (plane.status === Image.Ready) front = plane === fore
    }
    component Wall: Image {
        anchors.fill: parent
        fillMode: Image.PreserveAspectCrop
        sourceSize.width: Math.min(2560, Math.ceil(stage.width))
        asynchronous: true
        onStatusChanged: if (status === Image.Ready && source.toString() === stage.wallpaper)
                             stage.front = this === fore
    }
    Wall {
        id: back
        visible: fore.opacity < 1
        opacity: stage.live ? 0 : 1
    }
    Wall {
        id: fore
        opacity: stage.live ? 0 : stage.front ? 1 : 0
        Behavior on opacity { NumberAnimation { duration: stage.ms } }
    }
    // Dim the completed image, never the two planes separately. A translucent
    // foreground would otherwise bring the last practice wallpaper back.
    Rectangle {
        anchors.fill: parent
        color: "#090916"
        opacity: stage.live ? 0 : stage.sides ? .82 : stage.hands ? .58 : stage.door ? .40 : 0
        Behavior on opacity { NumberAnimation { duration: stage.ms } }
    }
    Rectangle {
        anchors.fill: parent
        gradient: Gradient {
            orientation: Gradient.Horizontal
            GradientStop { position: 0; color: stage.bookend || stage.aside ? "#fc070817" : "#50040912" }
            GradientStop { position: 0.43; color: stage.bookend || stage.aside ? "#d9090919" : "#08040912" }
            GradientStop { position: 0.72; color: "#04040912" }
        }
    }
    Rectangle {
        anchors.fill: parent
        gradient: Gradient {
            GradientStop { position: 0; color: "#ad060819" }
            GradientStop { position: 0.24; color: "transparent" }
            GradientStop { position: 0.53; color: "transparent" }
            GradientStop { position: 0.85; color: "#bc070819" }
            GradientStop { position: 1; color: "#ff070817" }
        }
    }
    Item {
        id: world
        anchors.centerIn: parent
        width: 1600
        height: 900
        scale: stage.zoom
        // Wall lights reach behind the visitor. The guide can be replaced independently of the scene.
        Item {
            id: host
            visible: !stage.plain
            width: stage.farewell ? 446 : stage.hands ? 306 : stage.aside ? 235 : stage.intro ? 590 : stage.studio ? 295 : 178
            height: stage.farewell ? 395 : stage.hands ? 316 : stage.aside ? 242 : stage.intro ? 475 : stage.studio ? 306 : 169
            x: stage.farewell ? 1004 : stage.hands ? 647 : stage.aside ? 83 : stage.intro ? 896 : stage.studio ? 1238 : 36
            y: stage.farewell ? 236 : stage.hands ? 347 : stage.aside ? 87 : stage.intro ? 186 : stage.studio ? 391 : 692
            z: 3
            Behavior on x { enabled: !Theme.less; NumberAnimation { duration: 450; easing.type: Easing.InOutCubic } }
            Behavior on y { enabled: !Theme.less; NumberAnimation { duration: 450; easing.type: Easing.InOutCubic } }
            Behavior on width { enabled: !Theme.less; NumberAnimation { duration: 410; easing.type: Easing.OutCubic } }
            Behavior on height { enabled: !Theme.less; NumberAnimation { duration: 410; easing.type: Easing.OutCubic } }
            Canvas {
                anchors.fill: parent
                property color light: Theme.accent
                property color side: Theme.accent2
                onLightChanged: requestPaint()
                onSideChanged: requestPaint()
                onPaint: {
                    const c = getContext("2d")
                    c.reset()
                    c.translate(width/2,height*.93)
                    c.scale(width/500,height/430)
                    const halo = c.createRadialGradient(0,0,1,0,0,250)
                    halo.addColorStop(0,Qt.alpha(light,.85))
                    halo.addColorStop(.52,Qt.alpha(side,.24))
                    halo.addColorStop(1,Qt.alpha(light,0))
                    c.scale(1,.128)
                    c.fillStyle=halo
                    c.fillRect(-250,-250,500,500)
                    const rim=c.createLinearGradient(-200,0,200,0)
                    rim.addColorStop(0,side)
                    rim.addColorStop(.46,"white")
                    rim.addColorStop(1,light)
                    c.strokeStyle=rim
                    for (let i of [100,167,210]) {
                        c.beginPath()
                        c.arc(0,0,i,0,Math.PI*2)
                        c.globalAlpha=i===167 ? .95 : .46
                        c.lineWidth=i===167 ? 5 : 2
                        c.stroke()
                    }
                }
            }
            GuideLight {
                anchors.horizontalCenter: parent.horizontalCenter
                width: Math.min(parent.width * .91, parent.height * .81)
                height: width
                y: parent.height * .035
                facingLeft: stage.bookend || stage.studio
                paused: stage.paused
            }
        }

        Column {
            visible: stage.farewell
            anchors.verticalCenter: parent.verticalCenter
            x: 112; width: 804; spacing: 23
            Caption { text: stage.chapter.title || "" }
            Copy {
                text: stage.beat.title || ""
                width: parent.width
                font.family: Theme.fontDisplay; font.pixelSize: 75
                minimumPixelSize: 40; fontSizeMode: Text.HorizontalFit
            }
            Copy {
                text: stage.beat.body || ""
                width: 746; wrapMode: Text.WordWrap
                font.pixelSize: 28 * Theme.ts; lineHeight: 1.22
            }
            Rectangle { width: 710; height: 1; color: "#4db7defe" }
            Column {
                visible: !!stage.beat.next?.title
                spacing: 7
                Caption { text: "NEXT UP"; color: "#ffcf88" }
                Copy { text: stage.beat.next?.title || ""; font.pixelSize: 31; font.bold: true }
                Copy { text: stage.beat.next?.say || ""; font.family: Theme.fontMono; color: Theme.accent }
                Copy {
                    visible: !!stage.beat.next?.auto
                    text: "Starts by itself in a moment. Esc stops here; bro tutorial picks it up later."
                    font.pixelSize: 17
                }
            }
            Row {
                spacing: 20
                Action {
                    visible: !!stage.beat.next?.title
                    label: "Keep going    Enter"; primary: true
                    onHit: Bridge.key("continue")
                }
                Action {
                    label: stage.beat.next?.title ? "Done for now    Esc" : "Done    Esc"
                    height: 60; confirm: true
                    onHit: Bridge.key("done")
                }
            }
        }
        Column {
            visible: stage.intro
            x: 126
            anchors.verticalCenter: parent.verticalCenter
            anchors.verticalCenterOffset: -8
            spacing: 28
            Caption { text: stage.chapter.kicker || ""; font.letterSpacing: 2 }
            Copy {
                text: (stage.beat.title || "").replace(" Around","\nAround")
                font.family: Theme.fontDisplay
                font.pixelSize: 111
                lineHeight: .95
            }
            Canvas {
                width: 660; height: 12
                onPaint: {
                    const c = getContext("2d")
                    c.reset()
                    const shine = c.createLinearGradient(0,0,width,0)
                    for (let i=0; i<Theme.rainbow.length; ++i)
                        shine.addColorStop(.74*i/(Theme.rainbow.length-1),Theme.rb(i))
                    shine.addColorStop(1,"transparent")
                    c.fillStyle = shine
                    for (let y=0;y<height;y++) {
                        c.globalAlpha = 1 / (1 + Math.pow(y - 6,2))
                        c.fillRect(0,y,width,1)
                    }
                }
            }
            Copy {
                width: 690
                wrapMode: Text.WordWrap
                lineHeight: 1.25
                color: "#e6e8f5"
                font.pixelSize: 27 * Theme.ts
                text: stage.beat.body || ""
            }
            Action {
                label: "Start tour   →"; primary: true; onHit: Bridge.key("next")
                Rectangle {
                    x: 12; y: parent.height - 5
                    width: (parent.width-24) * stage.remaining
                    height: 2; radius: 1; color: "#89091426"
                }
            }
        }

        Loader {
            active: stage.studio
            anchors.fill: parent
            sourceComponent: Item {
                Rectangle {
                    x: 75; y: 77
                    width: 430; height: 594
                    radius: 19
                    color: Theme.alpha(Theme.bg,.95)
                    border.color: Theme.alpha(Theme.accent,.65)
                    Loader {
                        anchors.fill: parent
                        anchors.margins: 3
                        source: "file://" + Theme.root + "/studio/ui/adaptive/Prism.qml"
                        onLoaded: {
                            item.edge = Qt.binding(() => Theme.accent)
                            item.side = Qt.binding(() => Theme.accent2)
                            item.beam = true
                        }
                    }
                    Loader {
                        x: 18; y: 15; width: 70; height: 70
                        Component.onCompleted: setSource("file://" + Theme.root + "/studio/ui/adaptive/Mark.qml", {name:"longboard"})
                    }
                    Copy { x: 95; y: 31; text: "Studio   /   Decks"; font.pixelSize: 26; font.bold: true }
                    Column {
                        x: 19; y: 99
                        spacing: 10
                        Repeater {
                            model: stage.decks
                            Rectangle {
                                id: option
                                required property int index
                                required property var modelData
                                readonly property bool selected: index === stage.choice
                                width: 392; height: 85
                                radius: 10
                                color: selected ? Theme.alpha(Theme.accent,.18) : pick.containsMouse ? "#343949" : "#b3181b29"
                                border.width: selected ? 2 : 1
                                border.color: selected ? Theme.accent : "#3dffffff"
                                Image {
                                    x: 10; y: 10; width: 112; height: 65
                                    sourceSize.width: 240
                                    source: option.modelData.picture ? "file://" + option.modelData.picture : ""
                                    fillMode: Image.PreserveAspectCrop
                                }
                                Copy {
                                    x: 140; y: 14; width: 210
                                    text: option.modelData.name
                                    elide: Text.ElideRight
                                    font.weight: Font.DemiBold
                                }
                                Row {
                                    x: 140; y: 55; spacing: 4
                                    Repeater {
                                        model: option.modelData.colors
                                        Rectangle {
                                            required property string modelData
                                            width: 26; height: 7; radius: 2
                                            color: modelData
                                        }
                                    }
                                }
                                Copy { x: 350; y: 28; text: "✓"; color: Theme.accent; visible: option.selected }
                                MouseArea {
                                    id: pick
                                    anchors.fill: parent
                                    enabled: stage.turn
                                    cursorShape: Qt.PointingHandCursor
                                    hoverEnabled: true
                                    onClicked: Bridge.send({ev:"row",i:option.index})
                                }
                            }
                        }
                    }
                }
                Column {
                    x: 580; y: 558
                    spacing: 6
                    Rectangle {
                        color: "#e50b0e1b"; radius: 5
                        width: mode.implicitWidth + 26; height: 33
                        Caption {
                            id: mode
                            anchors.centerIn: parent
                            text: stage.choice ? "PREVIEW" : "YOUR DECK"
                        }
                    }
                    Copy {
                        width: stage.plain ? 900 : 636
                        fontSizeMode: Text.HorizontalFit
                        minimumPixelSize: 38
                        text: stage.deck.name || ""
                        font.family: Theme.fontDisplay
                        font.pixelSize: 66
                        style: Text.Raised
                        styleColor: "#14141d"
                        elide: Text.ElideRight
                    }
                }
            }
        }
        Loader {
            anchors.fill: parent
            active: ["hardware","mixer"].includes(stage.info.panel)
            sourceComponent: PracticeAudio { info: stage.info; turn: stage.turn }
        }
        Loader {
            anchors.fill: parent
            active: stage.sides
            sourceComponent: SideView { info: stage.info; picture: stage.wallpaper; compact: stage.live }
        }
        Column {
            visible: stage.aside
            x: 85; y: stage.plain ? 322 : 355; width: 506; spacing: 18
            Copy {
                text: stage.beat.title || ""
                width: parent.width; wrapMode: Text.WordWrap
                font.pixelSize: 43 * Theme.ts; font.bold: true
                color: "#f4fbff"
            }
            Copy {
                text: stage.beat.body || ""
                width: parent.width; wrapMode: Text.WordWrap; lineHeight: 1.22
                font.pixelSize: 25 * Theme.ts
                color: "#e1eaff"
            }
            Rectangle { width: parent.width * stage.remaining; height: 3; color: Theme.accent }
        }
        Loader {
            active: stage.hands
            anchors.fill: parent
            sourceComponent: House { info: stage.info; beat: stage.beat; remaining: stage.remaining }
        }
        Glyph {
            visible: stage.beat.id === "keys_own"
            x: 990; y: 295; width: 270; height: width; name: "tower"
        }
        Loader {
            active: stage.toggles
            x: 622; y: 94; width: 938; height: 651
            sourceComponent: PracticeToggles { plugged: !!stage.info.plugged; missing: stage.info.missing || [] }
            opacity: active ? 1 : 0
            Behavior on opacity { NumberAnimation { duration: stage.ms } }
        }
        Image {
            x: 344; y: 130; width: 238; height: 185
            source: "headset.svg"; fillMode: Image.PreserveAspectFit
            opacity: stage.toggles && stage.info.plugged ? 1 : 0
            scale: .7 + .3 * opacity
            Behavior on opacity { NumberAnimation { duration: stage.ms; easing.type: Easing.OutCubic } }
        }
        Loader {
            active: stage.door
            x: 690; width: 815; y: 185; height: 525
            sourceComponent: Item {
                readonly property bool settings: stage.beat.id === "toggles_open"
                Loader {
                    anchors.horizontalCenter: parent.horizontalCenter
                    visible: !parent.settings
                    width: 211; height: width
                    Component.onCompleted: setSource("file://" + Theme.root + "/studio/ui/adaptive/Mark.qml",
                                                     {name: parent.settings ? "toggles" : "longboard"})
                }
                Glyph {
                    visible: parent.settings
                    name: "tower"; color: "#ffd080"
                    anchors.horizontalCenter: parent.horizontalCenter
                    y: 36; width: 138; height: width
                }
                Copy {
                    anchors.horizontalCenter: parent.horizontalCenter
                    y: 185; text: stage.beat.section || ""
                    style: Text.Outline; styleColor: "#090918"
                    font.family: Theme.fontDisplay; font.pixelSize: 74
                }
                TourChord {
                    y: 342; width: parent.width; size: 50
                    caps: stage.info.caps || []
                    hue: parent.settings ? "#ffd080" : Theme.accent
                }
            }
        }
        Row {
            visible: !stage.bookend
            x: 76; y: 22; spacing: 14
            Caption { text: (stage.chapter.title || "").toUpperCase(); color: "#edf4ff" }
            Caption { text: " / "; color: "#adb5cf" }
            Caption { text: stage.sides ? "KICKFLIP" : stage.hands || stage.beat.id === "keys_own" ? "SHORTCUTS" : "PRACTICE COPY"; color: "#ffda87" }
        }
        Rectangle {
            visible: !stage.bookend && !stage.aside && !stage.hands
            x: 54; y: 736; width: 1492; height: 143; radius: 22
            color: Theme.alpha(Theme.bg,.97)
            border.color: Theme.alpha(Theme.accent,.52)
            Loader {
                anchors.fill: parent
                anchors.margins: 5
                source: "file://" + Theme.root + "/studio/ui/adaptive/Prism.qml"
                onLoaded: {
                    item.edge = Qt.binding(() => Theme.accent)
                    item.side = Qt.binding(() => Theme.accent2)
                }
            }
            Column {
                x: stage.plain || stage.studio ? 36 : 166
                width: Math.min(1040, transport.x - parent.x - 18) - x
                anchors.verticalCenter: parent.verticalCenter
                spacing: 5
                Copy {
                    width: parent.width
                    text: stage.beat.title || ""
                    color: Theme.accent
                    font.pixelSize: 30 * Theme.ts
                    font.weight: Font.Bold
                    fontSizeMode: Text.HorizontalFit
                    minimumPixelSize: 22
                }
                Copy {
                    width: parent.width
                    text: stage.beat.body || ""
                    wrapMode: Text.WordWrap
                    lineHeight: lineCount > 2 ? .9 : 1      // three lines only happen with big text
                }
            }
            Rectangle {
                x: 30; y: parent.height - 2
                height: 3; radius: 2
                width: (parent.width - 60) * stage.remaining
                color: Theme.accent
            }
        }
        Rectangle {
            visible: stage.bookend || stage.aside || stage.hands
            anchors.centerIn: transport
            width: transport.width + 24; height: 58
            radius: 15
            color: "#c90c1021"; border.color: "#3c9cafdc"
        }
        Row {
            id: transport
            anchors.right: parent.right; anchors.rightMargin: 80
            y: stage.bookend || stage.aside || stage.hands ? 805 : 784
            spacing: 9
            Action { visible: stage.studio && stage.turn && stage.choice !== 0; confirm: true; label: "Done"; onHit: Bridge.key("continue") }
            Action { label: "Back"; onHit: Bridge.key("back") }
            Action { label: stage.paused ? "Resume" : "Pause"; onHit: Bridge.key("pause") }
            Action { visible: !stage.farewell; label: "Skip"; onHit: Bridge.key("next") }
            Action { label: stage.voiceOn ? "Voice on   V" : "Voice off   V"; confirm: stage.voiceOn; onHit: Bridge.key("voice") }
            Rectangle { height: 26; width: 1; anchors.verticalCenter: parent.verticalCenter; color: "#567f91ad" }
            Action { label: "Esc  ×"; onHit: Bridge.key(stage.farewell ? "done" : "quit") }
        }
    }
}
