import QtQuick
import "../../studio/ui/Nav.js" as Nav

// What happens when nobody touches the machine, in order: the desktop, the saver, the lock screen, dark, asleep.
// The four timers share one line, so moving one shows what it does to the rest.
Item {
    id: stage
    required property var studio
    required property var option
    required property real candidate
    // Another page can show Zone's timers: "zone.ac.idle" there, "ac.idle" at home.
    readonly property var name: String(option.key).split(".")
    readonly property string timer: name[name.length - 1]
    readonly property string profile: name[name.length - 2] || ""
    readonly property string home: name.length > 2 ? name[0] + "." : ""
    readonly property var timers: {
        studio.revision
        const own = {}
        for (const name of ["idle", "saver", "screen_off", "suspend"]) {
            const o = studio.options(studio.page).find(x => x.key === home + profile + "." + name)
            own[name] = Number(name === timer ? candidate : o?.current ?? o?.default ?? 0)
        }
        return own
    }
    readonly property var saver: {
        studio.revision
        const page = studio.known("zone"), o = page && studio.options(page).find(x => x.key === "saver")
        return o?.choices?.find(c => c.value === (o.current ?? o.default))
    }
    readonly property bool plays: timers.idle > 0 && timers.saver > 0 && saver?.value !== "none"
    readonly property string lockPicture: {
        const page = studio.known("bouncer")
        const o = page && studio.options(page).find(x => x.key === "background")
        const scene = o?.choices?.find(c => c.value === (o.current ?? o.default))?.preview
        return scene?.idle || scene?.image || studio.rootPath + "/bouncer/customize/previews/preset-neon-idle.jpg"
    }
    // Only what will happen: [name, seconds it lasts (0 = from here on), picture, the timer that ends it]
    readonly property var steps: {
        const t = timers, sleepsAt = t.suspend > 0 ? t.suspend : Infinity, out = []
        let at = 0
        const add = (name, lasts, picture, until) => {
            const end = Math.min(at + (lasts || Infinity), sleepsAt)
            if (at >= sleepsAt) return
            out.push({name, picture, until: end === sleepsAt ? "suspend" : until, lasts: end === Infinity ? 0 : end - at})
            at = end
        }
        add("Desktop", t.idle, studio.ridingDeck?.wallpaper, "idle")
        if (t.idle > 0) {
            if (plays) add(saver?.label || "Saver", t.saver, saver?.preview?.image, "saver")
            add("Locked", t.screen_off, lockPicture, "screen_off")
            if (t.screen_off > 0) add("Dark", 0, "", "")
        }
        if (sleepsAt < Infinity) out.push({name: "Asleep", picture: "", until: "", lasts: 0})
        return out
    }
    // What the timer in hand brings on.
    readonly property int brings: {
        // No saver in between: the lock screen is what comes.
        const at = timer === "saver" && !plays ? steps.findIndex(s => s.name === "Locked") - 1 : steps.findIndex(s => s.until === timer)
        return at < 0 ? 0 : Math.min(steps.length - 1, at + 1)
    }
    function said(seconds) {return Nav.amount({unit: " s"}, seconds)}
    readonly property bool tall: height > 215
    // The page draws the step in hand with the program itself: the saver, or the lock screen as it is set now.
    readonly property var live: {
        const step = steps[brings]?.name
        const locks = timer === "saver" || timer === "idle" && !plays
        const command = timer !== "idle" && timer !== "saver" ? null
            : studio.known(locks ? "bouncer" : "zone")?.guest
        return !tall || !command ? null : {
            command, say: locks ? {show: "", value: ""} : {show: "saver", value: saver.value},
            on: step === (locks ? "Locked" : saver?.label || "Saver"),
            place: Qt.rect(view.x, view.y, view.width, view.height)
        }
    }
    readonly property real gap: 6
    Component.onCompleted: { for (const id of ["zone", "bouncer"]) studio.ask(studio.known(id)) }
    Accessible.name: steps.map(s => s.name + (s.lasts ? " for " + said(s.lasts) : "")).join(", ")

    Rectangle {
        id: view
        visible: stage.tall
        anchors.horizontalCenter: parent.horizontalCenter
        height: stage.height - strip.height - 26
        width: Math.min(parent.width, height * Math.max(1.25, Screen.width / Math.max(1, Screen.height)))
        color: "#05070c"
        border.color: Qt.tint(stage.studio.panel, Qt.alpha(stage.studio.accent, 0.48))
        Image {
            anchors.fill: parent; anchors.margins: 1
            source: stage.studio.localUrl(stage.steps[stage.brings]?.picture)
            asynchronous: true; retainWhileLoading: !!stage.steps[stage.brings]?.picture; sourceSize.width: 1100
            fillMode: Image.PreserveAspectCrop
        }
        Text {
            anchors.centerIn: parent
            visible: !stage.steps[stage.brings]?.picture
            text: stage.steps[stage.brings]?.name === "Asleep" ? "Asleep" : "Screens off"
            color: "#5d7186"; font.family: "Inter"; font.pixelSize: 20
        }
    }
    Row {
        id: strip
        anchors.bottom: parent.bottom; anchors.bottomMargin: stage.tall ? 8 : 0
        width: parent.width; height: stage.tall ? 96 : Math.min(120, stage.height)
        spacing: stage.gap
        Repeater {
            model: stage.steps
            Item {
                id: step
                required property var modelData
                required property int index
                readonly property bool bringer: modelData.until === stage.timer
                // A minute and an hour both have to fit: longer is wider, but not in proportion.
                readonly property real share: 1.4 + (modelData.lasts ? Math.log2(1 + modelData.lasts / 20) * 0.45 : 0)
                readonly property real whole: stage.steps.reduce((sum, s) => sum + 1.4 + (s.lasts ? Math.log2(1 + s.lasts / 20) * 0.45 : 0), 0)
                width: (strip.width - stage.gap * (stage.steps.length - 1)) * share / whole
                height: strip.height
                Behavior on width { enabled: !stage.studio.calm; NumberAnimation { duration: 120; easing.type: Easing.OutCubic } }
                Rectangle {
                    id: frame
                    width: parent.width; height: parent.height - 42
                    color: "#05070c"; clip: true
                    border.width: step.index === stage.brings ? 2 : 1
                    border.color: step.index === stage.brings ? stage.studio.accent : "#2b4055"
                    Image {
                        anchors.fill: parent; anchors.margins: frame.border.width
                        source: stage.studio.localUrl(step.modelData.picture)
                        asynchronous: true; sourceSize.height: 200; fillMode: Image.PreserveAspectCrop
                    }
                }
                Text {
                    y: frame.height + 4; width: parent.width; elide: Text.ElideRight
                    text: step.modelData.name; color: "#ecf8ff"; font.family: "Inter"; font.pixelSize: 13; font.weight: Font.DemiBold
                }
                Text {
                    y: frame.height + 21; width: parent.width; elide: Text.ElideRight
                    text: step.modelData.lasts ? stage.said(step.modelData.lasts) : ""
                    color: step.bringer ? stage.studio.accent : "#9fbbcc"; font.family: "Inter"; font.pixelSize: 13
                    font.weight: step.bringer ? Font.Bold : Font.Normal
                }
            }
        }
    }
}
