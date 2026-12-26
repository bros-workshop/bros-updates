import QtQuick
import Quickshell.Io

// The boot menu, drawn the way the loader draws it with these settings (lib/studio_stage.py).
Item {
    id: stage
    required property var studio
    required property var option
    // The style under the pointer, or the title being typed.
    required property var candidate
    property bool resting: false
    readonly property bool ready: picture.status === Image.Ready || !!picture.shown
    readonly property string question: about(candidate)
    function about(value) {
        studio.revision
        const all = studio.options(studio.page), ask = {}
        for (const name of ["style", "branding", "wallpaper", "wordmark"]) {
            const key = "dropin.limine." + name
            ask[name] = (option.key === key ? value : all.find(o => o.key === key)?.current) ?? null
        }
        // Only the minimal menu has the wordmark.
        if (option.key === "dropin.limine.wordmark") ask.style = "minimal"
        return JSON.stringify(ask)
    }
    property var seen: ({})
    property string asked: ""
    onQuestionChanged: ask()
    function ask() {
        // Its settings are still being read.
        if (!JSON.parse(question).style) return
        if (seen[question]) picture.source = studio.localUrl(seen[question])
        // With the one in question there, the other choices are next.
        const next = [question, ...(option.choices?.map(c => c.value) ?? (option.type === "toggle" ? [true, false] : [])).map(about)]
            .find(q => !seen[q])
        if (next && maker.running && !asked) maker.write((asked = next) + "\n")
    }
    Process {
        id: maker
        command: ["python3", "-B", stage.studio.rootPath + "/dropin/lib/studio_stage.py", "menu"]
        running: stage.visible
        stdinEnabled: true
        // Asked any sooner, it would answer twice.
        property bool up: false
        onStarted: { up = true; stage.asked = ""; stage.ask() }
        onExited: up = false
        stdout: SplitParser {
            onRead: line => {
                stage.seen[stage.asked] = JSON.parse(line).image
                stage.asked = ""
                stage.ask()
            }
        }
    }
    // The small picture of the style, until the first one is drawn.
    Image {
        anchors.fill: picture
        visible: !picture.shown
        readonly property string style: JSON.parse(stage.question).style || ""
        source: style ? stage.studio.localUrl(stage.studio.rootPath + "/dropin/customize/previews/" + style + ".png") : ""
    }
    Image {
        id: picture
        property bool shown: false
        anchors.centerIn: parent
        width: Math.floor(Math.min(parent.width, parent.height * 16 / 9)); height: Math.floor(width * 9 / 16)
        // The last one stays until the next is there.
        retainWhileLoading: true
        asynchronous: true; mipmap: true
        onStatusChanged: if (status === Image.Ready) shown = true
    }
}
