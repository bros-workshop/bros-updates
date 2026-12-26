import QtQuick
import QtQuick.Effects
import "Nav.js" as Nav

Item {
    id: preview
    required property var studio
    required property var option
    required property real candidate
    // The real program is about to draw this: no still of the draft is worth making.
    property bool hosted: false
    readonly property real low: option.min ?? 0
    readonly property real high: option.max ?? 100
    readonly property real fraction: high > low ? Math.max(0, Math.min(1, (candidate - low) / (high - low))) : 0
    readonly property string key: "" + (option.key || "")
    readonly property string kind: illustration()
    readonly property bool workspaceCount: key === "workspaces.count" && kind === "count"
    readonly property string valueText: Nav.amount(option, candidate)
    // A stage may have a program draw part of it: {command, say, on, place}, the place in our own units.
    readonly property var live: {
        const want = visual.item?.live, at = want?.place
        return !want ? null : {command: want.command, say: want.say, on: want.on, place: Qt.rect(sketch.x + at.x, sketch.y + at.y, at.width, at.height)}
    }
    readonly property string ownerStage: {
        if (studio.page.id === "fit" && key === "lean" && option.preview?.stage === "cursor")
            return "fit/customize/FitCursorStage.qml";
        if (studio.page.id === "fluid" && ["brush","swirl","linger","brightness"].includes(key) && option.preview?.stage === "plasma")
            return "fluid/customize/PlasmaStage.qml";
        if (option.owner === "zone" ? /^zone\.(ac|battery)\./.test(key) : studio.page.id === "zone" && /^(ac|battery)\./.test(key))
            return "zone/customize/EveningStage.qml";
        return "";
    }
    function illustration() {
        const hint = option.preview?.schematic;
        if (["angle", "size", "spacing", "rounding", "border", "blur", "opacity",
             "brightness", "speed", "time", "count", "level"].includes(hint))
            return hint;
        if (/angle|^lean$|^fov$|^swirl$/.test(key) || option.unit === "°") return "angle";
        if (/gap|distance/.test(key)) return "spacing";
        if (/round|curvature/.test(key)) return "rounding";
        if (/border$/.test(key)) return "border";
        if (/samples?|passes?|fingers|segments|min_layers/.test(key)) return "count";
        if (/opacity|^.*dim_strength|^.*dim_special/.test(key)) return "opacity";
        if (/brightness|contrast|vibrancy|background_dim/.test(key)) return "brightness";
        if (/blur|fade|bloom|shine|glow|shadow/.test(key)) return "blur";
        if (/speed|fps|stiffness|damping|intensity/.test(key)) return "speed";
        if (/duration|time|period|delay|seconds|^linger$/.test(key) || /^(ms|s)$/.test((option.unit || "").trim())) return "time";
        if (/size|brush|^zoom$/.test(key) || /^(px|pt)$/.test((option.unit || "").trim())) return "size";
        return "level";
    }

    CandidateRenderer {
        id: frames
        studio: preview.studio
        option: preview.option
        candidate: preview.candidate
        requested: preview.visible && !preview.hosted && !studio.page.live_preview && visual.status !== Loader.Ready
    }
    Rectangle {
        id: panel
        anchors.fill: parent
        color: studio.base
        radius: 8
        border.width: 1
        border.color: Qt.tint(studio.panel, Qt.alpha(studio.accent, 0.48))

        Loader {
            id: sketch
            anchors.fill: parent
            anchors.margins: Math.min(30, panel.height * 0.12)
            anchors.bottomMargin: preview.workspaceCount || preview.ownerStage.startsWith("zone/") ? anchors.margins : 46
            visible: visual.status !== Loader.Ready && image.status !== Image.Ready
            active: preview.visible && visible
            sourceComponent: {
                switch (preview.kind) {
                case "angle": return angle;
                case "time":
                case "speed": return motion;
                case "level": return track;
                case "opacity":
                case "brightness":
                case "blur": return glass;
                case "count": return preview.workspaceCount ? workspaces : count;
                default: return specimen;
                }
            }
        }

        Loader {
            id: visual
            anchors.fill: sketch
            property string stageFile: preview.visible ? preview.ownerStage : ""
            onStageFileChanged: {
                if (!stageFile) { source = ""; return; }
                setSource(studio.localUrl(studio.rootPath + "/" + stageFile), {
                    studio: studio,
                    option: Qt.binding(() => preview.option),
                    candidate: Qt.binding(() => preview.candidate)
                });
            }
        }

        Image {
            id: image
            anchors.fill: sketch
            retainWhileLoading: true
            source: frames.image || studio.localUrl(option.preview?.image)
            asynchronous: true
            fillMode: Image.PreserveAspectFit
            visible: status === Image.Ready && visual.status !== Loader.Ready && !reference.ready
        }

        MotionPreview {
            id: reference
            anchors.fill: sketch
            movie: {
                const media = preview.option.preview;
                return preview.studio.localUrl(media?.loop || media?.anim || media?.animation);
            }
            requested: preview.visible && !!movie
                && (!!preview.studio.spin?.local || (!preview.studio.calm && !frames.image && visual.status !== Loader.Ready))
        }

        Text {
            anchors.left: parent.left
            anchors.leftMargin: 16
            anchors.bottom: parent.bottom
            anchors.bottomMargin: 13
            color: studio.dim
            text: frames.error || (visual.status === Loader.Error ? "Interactive preview unavailable"
                : reference.ready || (image.visible && !frames.image) ? "Reference sample" : "")
            width: parent.width * .7
            elide: Text.ElideRight
            font.family: studio.face
            font.pixelSize: 13
        }
        Text { Accessible.ignored: true
            anchors.right: parent.right
            anchors.rightMargin: 16
            anchors.bottom: parent.bottom
            anchors.bottomMargin: 12
            color: studio.ink
            visible: !preview.workspaceCount && !preview.ownerStage.startsWith("zone/")
            text: preview.valueText
            font.family: studio.face
            font.pixelSize: 16
        }
    }

    Component {
        id: angle
        Item {
            Rectangle {
                id: dial
                anchors.centerIn: parent
                width: Math.min(parent.width * 0.72, parent.height * 0.92)
                height: width
                radius: width / 2
                color: studio.panel
                border.color: Qt.alpha(studio.dim, 0.48)
                Repeater {
                    model: 12
                    Item {
                        anchors.fill: parent
                        rotation: index * 30
                        required property int index
                        Rectangle {
                            anchors.horizontalCenter: parent.horizontalCenter
                            y: 5
                            width: 2
                            height: 5
                            color: Qt.alpha(studio.dim, 0.7)
                        }
                    }
                }
                Item {
                    anchors.fill: parent
                    rotation: preview.candidate
                    Rectangle {
                        anchors.horizontalCenter: parent.horizontalCenter
                        y: dial.height * 0.15
                        width: 3
                        height: dial.height * 0.35
                        radius: 2
                        color: studio.accent
                    }
                    Repeater {
                        model: 2
                        Rectangle {
                            required property int index
                            width: 3
                            height: dial.height * 0.10
                            radius: 2
                            x: (parent.width - width) / 2
                            y: dial.height * 0.13
                            transformOrigin: Item.Top
                            rotation: index ? 40 : -40
                            color: studio.accent
                        }
                    }
                }
                Rectangle {
                    anchors.centerIn: parent
                    width: 10
                    height: width
                    radius: 5
                    color: studio.accent
                }
            }
        }
    }

    Component {
        id: track
        Item {
            Row {
                anchors.centerIn: parent
                spacing: 5
                Repeater {
                    model: 21
                    Rectangle {
                        required property int index
                        width: Math.max(3, Math.min(12, (sketch.width - 105) / 21))
                        height: index % 5 === 0 ? 28 : 19
                        radius: 3
                        y: (28 - height) / 2
                        color: index / 20 <= preview.fraction ? studio.accent : Qt.alpha(studio.dim, 0.22)
                    }
                }
            }
        }
    }

    Component {
        id: motion
        Item {
            id: motionScene
            readonly property real value: Math.max(0, preview.candidate)
            readonly property real durationMs: preview.kind === "time"
                ? value * ((preview.option.unit || "").trim() === "ms" ? 1 : 1000)
                : preview.key === "animations.speed" ? 1000 * value
                : (preview.option.unit || "").trim() === "×" ? 1000 / Math.max(0.01, value)
                : 1600 - 1300 * preview.fraction
            property real progress: 0
            NumberAnimation on progress {
                from: 0
                to: 1
                duration: Math.round(Math.max(120, Math.min(2147483647, motionScene.durationMs)))
                loops: Animation.Infinite
                running: motionScene.value > 0 && preview.visible && !studio.calm && preview.Window.active
            }
            Rectangle {
                id: path
                anchors.centerIn: parent
                width: parent.width * 0.74
                height: 2
                color: Qt.alpha(studio.dim, 0.38)
                Row {
                    anchors.bottom: parent.top
                    spacing: (path.width - 2) / 4 - 2
                    Repeater {
                        model: 5
                        Rectangle {
                            required property int index
                            width: 2
                            height: index % 4 === 0 ? 12 : 7
                            color: Qt.alpha(studio.dim, 0.58)
                        }
                    }
                }
                Rectangle {
                    x: (studio.calm ? preview.fraction : motionScene.progress) * (parent.width - width)
                    anchors.verticalCenter: parent.verticalCenter
                    width: 16
                    height: width
                    radius: width / 2
                    color: studio.accent
                }
            }
        }
    }

    Component {
        id: workspaces
        WorkspaceCount {
            studio: preview.studio
            readyCount: Math.round(preview.candidate)
            capacity: Math.round(preview.high)
        }
    }

    Component {
        id: count
        Item {
            Grid {
                readonly property int shown: Math.min(100, Math.max(1, Math.round(preview.high)))
                anchors.centerIn: parent
                columns: Math.min(10, shown)
                spacing: 6
                Repeater {
                    model: parent.shown
                    Rectangle {
                        required property int index
                        width: Math.max(5, Math.min(20, sketch.height / 10 - 4))
                        height: width
                        radius: 3
                        color: index < Math.round(preview.candidate * Math.min(1, 100 / Math.max(1, preview.high)))
                            ? studio.accent : Qt.alpha(studio.dim, 0.22)
                    }
                }
            }
        }
    }

    Component {
        id: glass
        Item {
            id: samples
            readonly property bool frost: preview.kind === "blur"
            Rectangle {
                id: backdrop
                anchors.fill: parent
                color: studio.panel
                clip: true
                Repeater {
                    model: 7
                    Rectangle {
                        required property int index
                        x: index * backdrop.width / 7 - width / 2
                        anchors.verticalCenter: parent.verticalCenter
                        width: backdrop.width / 12
                        height: backdrop.height * 1.8
                        rotation: 32
                        color: index % 2 ? Qt.alpha(studio.accent, 0.65) : Qt.alpha(studio.dim, 0.65)
                    }
                }
                Image {
                    anchors.fill: parent
                    source: studio.localUrl(studio.ridingDeck.wallpaper || "")
                    sourceSize.width: Math.round(parent.width)
                    asynchronous: true
                    fillMode: Image.PreserveAspectCrop
                }
            }
            Repeater {
                model: 2
                Rectangle {
                    id: pane
                    required property int index
                    x: samples.width * (index ? 0.54 : 0.09)
                    anchors.verticalCenter: parent.verticalCenter
                    width: samples.width * 0.37
                    height: samples.height * 0.68
                    color: "transparent"
                    clip: true
                    MultiEffect {
                        visible: pane.index === 1 && samples.frost && preview.fraction > 0
                        x: -pane.x
                        y: -pane.y
                        width: backdrop.width
                        height: backdrop.height
                        source: visible ? backdrop : null
                        autoPaddingEnabled: false
                        blurEnabled: visible
                        blurMax: 64
                        blur: Math.sqrt(preview.fraction)
                    }
                    Rectangle {
                        anchors.fill: parent
                        color: studio.base
                        opacity: !pane.index ? 0 : preview.kind === "opacity"
                            ? (/dim/.test(preview.key) ? preview.fraction : Math.min(1, Math.max(0, preview.candidate))) : 0.24
                    }
                    Rectangle {
                        anchors.fill: parent
                        visible: pane.index === 1 && preview.kind === "brightness"
                        color: preview.fraction < 0.5 ? "black" : "white"
                        opacity: 0.65 * Math.abs(preview.fraction * 2 - 1)
                    }
                    Rectangle {
                        anchors.fill: parent
                        color: "transparent"
                        border.color: pane.index ? studio.accent : studio.dim
                    }
                    Text {
                        anchors.bottom: parent.bottom
                        anchors.bottomMargin: 8
                        anchors.horizontalCenter: parent.horizontalCenter
                        text: pane.index ? "Candidate" : "Reference"
                        color: "white"
                        style: Text.Outline
                        styleColor: studio.base
                        font.family: studio.face
                        font.pixelSize: 13
                    }
                }
            }
        }
    }

    Component {
        id: specimen
        Item {
            id: scene
            readonly property bool fontSize: preview.kind === "size" && (preview.option.unit || "").trim() === "pt"
            readonly property bool brush: preview.key === "brush"
            readonly property bool pixelUnits: (preview.option.unit || "").trim() === "px"
            readonly property real unitScale: Math.min(1, width / 370, height / 190)
            readonly property real candidatePx: Math.max(0, preview.candidate) * unitScale
            readonly property real modelSize: 180 * unitScale

            Item {
                id: example
                anchors.left: parent.left
                anchors.right: parent.right
                anchors.top: parent.top
                anchors.bottom: ruler.visible ? ruler.top : parent.bottom
                Repeater {
                    model: preview.kind === "spacing" ? 2 : 0
                    Rectangle {
                        required property int index
                        readonly property real gap: scene.pixelUnits ? scene.candidatePx : preview.fraction * scene.width * 0.52
                        width: scene.modelSize * 0.40
                        height: scene.modelSize * 0.54
                        x: example.width / 2 + (index ? gap / 2 : -gap / 2 - width)
                        anchors.verticalCenter: parent.verticalCenter
                        radius: 6
                        color: studio.panel
                        border.color: studio.accent
                    }
                }
                Item {
                    anchors.centerIn: parent
                    width: Math.min(parent.width * 0.55, 230)
                    height: 55
                    visible: scene.brush
                    rotation: -13
                    Rectangle {
                        anchors.centerIn: parent
                        width: parent.width
                        height: Math.max(1, preview.candidate * 17 * scene.unitScale)
                        radius: height / 2
                        gradient: Gradient {
                            orientation: Gradient.Horizontal
                            GradientStop { position: 0; color: Qt.alpha(studio.accent, 0.06) }
                            GradientStop { position: 0.72; color: Qt.alpha(studio.accent, 0.65) }
                            GradientStop { position: 1; color: studio.accent }
                        }
                    }
                    Rectangle {
                        x: parent.width - width
                        anchors.verticalCenter: parent.verticalCenter
                        width: Math.max(2, preview.candidate * 7 * scene.unitScale)
                        height: width
                        radius: width / 2
                        color: studio.ink
                    }
                }
                Rectangle {
                    anchors.centerIn: parent
                    readonly property real diameter: scene.pixelUnits ? scene.candidatePx : scene.modelSize * (0.2 + preview.fraction * 0.58)
                    readonly property bool circle: preview.kind === "size" && !scene.fontSize
                    width: circle ? diameter : scene.modelSize
                    height: circle ? diameter : Math.min(scene.modelSize, example.height - 4)
                    radius: circle ? width / 2 : preview.kind === "rounding"
                        ? Math.min(width / 2, height / 2, scene.pixelUnits ? scene.candidatePx : preview.fraction * 65 * scene.unitScale) : 6
                    color: studio.panel
                    border.width: preview.kind === "border" ? Math.round(scene.candidatePx) : 1
                    border.color: studio.accent
                    visible: !scene.brush && preview.kind !== "spacing"
                    Text {
                        anchors.centerIn: parent
                        visible: scene.fontSize
                        text: "Aa"
                        color: studio.ink
                        font.family: /mono/.test(preview.key) ? "monospace" : studio.face
                        font.pointSize: Math.max(1, preview.candidate * scene.unitScale)
                    }
                }
            }
            Item {
                id: ruler
                visible: scene.pixelUnits
                width: 100 * scene.unitScale
                height: 29
                anchors.horizontalCenter: parent.horizontalCenter
                anchors.bottom: parent.bottom
                Rectangle {
                    width: parent.width
                    height: 1
                    y: 6
                    color: studio.dim
                }
                Repeater {
                    model: 11
                    Rectangle {
                        required property int index
                        x: index * 10 * scene.unitScale
                        width: 1
                        height: index % 5 === 0 ? 8 : 5
                        color: studio.dim
                    }
                }
                Text {
                    text: "100 px"
                    y: 10
                    anchors.horizontalCenter: parent.horizontalCenter
                    color: studio.dim
                    font.family: studio.face
                    font.pixelSize: 12
                }
            }
        }
    }
}
