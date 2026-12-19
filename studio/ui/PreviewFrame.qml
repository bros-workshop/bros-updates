import QtQuick
import QtQuick.Controls
import QtQuick.Effects
import "adaptive" as A

Item {
    id: frame
    required property var studio
    readonly property bool speech: studio.page.id === "bruddy" && ["talk", "bubble_style", "speaker_name"].includes(studio.option.key)
    property string still: speech ? "" : studio.still
    readonly property bool groupedSample: studio.option.can_render_candidate === true && ["multi", "order", "pool"].includes(studio.option.type)
    property string movie: groupedSample ? studio.localUrl(studio.preview.loop || studio.preview.anim || studio.preview.animation) : studio.loop
    readonly property string strip: studio.localUrl(studio.preview.strip)
    readonly property bool stripReady: !!strip && desktopStrip.ready
    property bool hoverPreview: !!studio.hoverChoice && studio.hoverChoice !== studio.choice
    property bool optIn: !!studio.shown.opt_in
    property bool playMotion: false
    readonly property bool motionNeedsPlay: studio.calm || optIn || groupedSample
    readonly property bool motionAllowed: studio.page.id !== "bouncer" || studio.displayedState === 0
    onMovieChanged: playMotion = false
    onMotionNeedsPlayChanged: playMotion = false
    property string caption: ""
    readonly property bool waveform: !studio.silentCaption && (!!studio.shown.waveform?.image || !!studio.soundPreview?.image)
    readonly property bool maskMedia: GraphicsInfo.api !== GraphicsInfo.Software && !waveform && !!(still || movie || strip)
    property bool audition: false
    property bool playingSound: false
    property int durationMs: 1200
    signal play
    // Keep the previous decoded still for the same subject until its replacement can paint.
    property int front: 0
    readonly property string mediaKey: studio.mediaKey
    property bool sameSubjectFade: false
    function updateStill() {
        if (!still || strip) {
            first.source = "";
            second.source = "";
            return;
        }
        const current = front === 0 ? first : second;
        if (current.source.toString() === still) {
            current.subject = mediaKey;
            return;
        }
        sameSubjectFade = studio.page.id === "bouncer" && current.subject === mediaKey && current.status === Image.Ready;
        const next = front === 0 ? second : first;
        next.subject = mediaKey;
        if (next.source.toString() !== still)
            next.source = still;
        else if (next.status === Image.Ready)
            front = front === 0 ? 1 : 0;
    }
    onStripChanged: Qt.callLater(updateStill)
    onStillChanged: if (first && second) updateStill()
    onMediaKeyChanged: {
        playMotion = false;
        Qt.callLater(updateStill);
    }
    Component.onCompleted: updateStill()
    Loader {
        anchors.fill: parent
        active: frame.visible && frame.speech
        sourceComponent: LittleBroPreview {
            controls: adapter
            QtObject {
                id: adapter
                readonly property var app: frame.studio
                readonly property var fields: {
                    app.revision
                    const result = {}
                    for (const opt of app.options(app.page)) result[opt.key] = opt
                    return result
                }
                function value(key) {
                    return key === app.option.key ? app.shown.value ?? app.option.current
                                                  : fields[key]?.current ?? fields[key]?.default
                }
            }
        }
    }
    Rectangle {
        id: borderBox
        visible: !frame.speech
        anchors.centerIn: parent
        width: Math.min(parent.width, parent.height * 16 / 9)
        height: width * 9 / 16
        color: studio.base
        radius: 8
        border.width: 1
        border.color: Qt.tint(studio.panel, Qt.alpha(studio.accent, 0.48))
        Item {
            anchors.fill: parent
            anchors.margins: 1
            layer.enabled: frame.maskMedia
            layer.effect: MultiEffect {
                maskEnabled: true
                maskSource: mask
                maskThresholdMin: 0.5
                maskSpreadAtMin: 1
            }
            Image {
                id: first
                anchors.fill: parent
                transform: Scale { origin.y: first.height / 2; yScale: frame.waveform ? frame.studio.soundLevel / 100 : 1 }
                asynchronous: true
                sourceSize.width: frame.waveform ? Math.max(1, Math.round(width * Screen.devicePixelRatio)) : -1
                fillMode: frame.waveform ? Image.PreserveAspectFit : Image.PreserveAspectCrop
                property string subject: ""
                visible: subject === frame.mediaKey
                opacity: frame.front === 0 ? 1 : 0
                onStatusChanged: if (status === Image.Ready && subject === frame.mediaKey && source.toString() === frame.still)
                    frame.front = 0
                Behavior on opacity {
                    NumberAnimation {
                        duration: frame.sameSubjectFade && !studio.calm ? 200 : 0
                    }
                }
            }
            Image {
                id: second
                anchors.fill: parent
                transform: Scale { origin.y: second.height / 2; yScale: frame.waveform ? frame.studio.soundLevel / 100 : 1 }
                asynchronous: true
                sourceSize.width: frame.waveform ? Math.max(1, Math.round(width * Screen.devicePixelRatio)) : -1
                fillMode: frame.waveform ? Image.PreserveAspectFit : Image.PreserveAspectCrop
                property string subject: ""
                visible: subject === frame.mediaKey
                opacity: frame.front === 1 ? 1 : 0
                onStatusChanged: if (status === Image.Ready && subject === frame.mediaKey && source.toString() === frame.still)
                    frame.front = 1
                Behavior on opacity {
                    NumberAnimation {
                        duration: frame.sameSubjectFade && !studio.calm ? 200 : 0
                    }
                }
            }
            Rectangle {
                anchors.fill: parent
                visible: !!frame.strip
                gradient: Gradient {
                    GradientStop { position: 0; color: studio.panel }
                    GradientStop { position: 1; color: studio.base }
                }
                Image {
                    anchors.fill: parent
                    source: frame.strip ? studio.localUrl(studio.ridingDeck.wallpaper) : ""
                    asynchronous: true
                    fillMode: Image.PreserveAspectCrop
                }
                BarStrip {
                    id: desktopStrip
                    anchors.fill: parent
                    source: frame.strip
                }
            }
            MotionPreview {
                id: motion
                movie: frame.movie
                requested: frame.motionAllowed && (!frame.motionNeedsPlay || frame.playMotion)
                suspended: studio.spin
                fillMode: Image.PreserveAspectCrop
            }
            ChoiceSample {
                anchors.centerIn: parent
                width: parent.width * .85
                studio: frame.studio
                caption: frame.caption
                visible: !frame.speech && !frame.still && !frame.strip && !motion.ready
            }
            Label {
                visible: !!studio.silentCaption && !!frame.still
                anchors.bottom: parent.bottom
                width: parent.width
                padding: 6
                wrapMode: Text.Wrap
                horizontalAlignment: Text.AlignHCenter
                text: studio.silentCaption || ""
                color: studio.ink
                background: Rectangle { color: Qt.alpha(studio.base, .9) }
            }
            Rectangle {
                height: parent.height
                width: 2
                color: studio.ink
                visible: frame.playingSound
                NumberAnimation on x {
                    from: 0
                    to: borderBox.width
                    duration: frame.durationMs
                    running: frame.playingSound && !studio.calm
                }
            }
            A.Chip {
                objectName: "motionPreview"
                picked: frame.playMotion
                anchors.right: parent.right
                anchors.bottom: parent.bottom
                anchors.margins: 8
                visible: !!frame.movie && frame.motionAllowed && frame.motionNeedsPlay && !frame.hoverPreview && !studio.spin
                text: frame.playMotion ? "Stop motion" : "▶  Play preview"
                Accessible.name: frame.playMotion ? "Stop motion preview" : "Play motion preview"
                onClicked: frame.playMotion = !frame.playMotion
            }
            RoundButton {
                anchors.centerIn: parent
                visible: frame.audition
                text: frame.playingSound ? "■  Stop" : "▶  Play"
                Accessible.name: frame.playingSound ? "Stop sound" : "Play sound"
                onClicked: frame.play()
                font.pixelSize: 17
            }
        }
        Rectangle {
            id: mask
            anchors.fill: parent
            radius: 8
            layer.enabled: frame.maskMedia
            visible: false
        }
    }
}
