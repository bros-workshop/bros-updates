import QtQuick
import QtTest

// The pages with a build of their own, by hand. test_own_pages.py checks what is saved at each AT line.
Item {
    id: journey
    required property var studio
    required property var host
    property string route
    readonly property var fitting: studio.fitting
    readonly property var panel: host.editor.group
    property int step: 0
    property int ticks: 0   // spent on this step
    onStepChanged: ticks = 0
    property int rest: 0
    TestEvent { id: events }
    function find(item, match) {
        if (!item.visible || !item.opacity) return null
        if (match(item)) return item
        for (const child of item.children) {
            const found = find(child, match)
            if (found) return found
        }
        return null
    }
    function word(text) { return find(host, item => item.text === text) }
    function named(name) { return find(host, item => item.objectName === name) }
    function fail(why) {
        console.error("OWN_FAIL", step, why, studio.status, JSON.stringify(fitting.worn), fitting.error, JSON.stringify(studio.errors),
            "writing", host.writing, "facts", !!studio.page?.facts_pending, !!studio.waitingFactsRequest, "fitting", fitting.busy, "panel", panel?.busy, JSON.stringify(panel?.owed))
        stop.stop()
        Qt.quit()
    }
    function at(name) { console.log("AT", name); rest = 6; step++ }
    function click(item) {
        if (!item?.enabled) return false
        // A save makes the rows again, and this can come before the next frame has placed them.
        for (let place = item; place; place = place.parent) place.forceLayout?.()
        panel.reveal(item)
        events.mouseClick(item, item.width / 2, item.height / 2, Qt.LeftButton, Qt.NoModifier, -1)
        rest = 2
        step++
        return true
    }
    function undo() { events.keyClick(Qt.Key_Z, Qt.ControlModifier, -1); rest = 2; step++ }
    readonly property bool still: !fitting.busy && !panel?.busy && !studio.waitingFactsRequest
    function now(key) { return panel.fields[key]?.current }
    readonly property var energy: [
        () => { if (fitting.answered) fitting.live ? at("start") : fail(fitting.why) },
        // The level in force now is worn first.
        () => click(named("level:send.auto.on_ac:chill")),
        () => { if (fitting.wearing && word("Keep") && word("Put back")) at("trying") },
        () => click(word("Put back")),
        () => { if (!fitting.wearing && now("send.auto.on_ac") === "full-send") at("start") },
        () => click(named("level:send.auto.on_ac:chill")),
        () => { if (fitting.wearing) click(word("Keep")) },
        () => { if (!fitting.wearing && now("send.auto.on_ac") === "chill") at("kept") },
        // Another situation has nothing to show, so it is saved. Undo takes the newest first.
        () => click(named("level:send.auto.gaming:chill")),
        () => { if (now("send.auto.gaming") === "chill") at("games") },
        () => undo(),
        () => { if (now("send.auto.gaming") === "locked-in") at("kept") },
        () => undo(),
        () => { if (now("send.auto.on_ac") === "full-send") at("start") },
        () => click(named("effect:send.auto.on_battery:fluid")),
        () => { if (panel.doing("chill", panel.effects.find(e => e.key === "fluid")) === "full") at("held") },
        () => click(named("effect:send.auto.on_battery:fluid")),
        () => { if (panel.doing("chill", panel.effects.find(e => e.key === "fluid")) === "lighter") at("start") },
        () => click(named("time:zone.battery.suspend")),
        () => click(named("stop:zone.battery.suspend:1800")),
        () => { if (now("zone.battery.suspend") === 1800) at("asleep") },
        () => undo(),
        () => { if (now("zone.battery.suspend") === 900) at("start") }
    ]
    readonly property var pace: ["roam.margin", "roam.cooldown"].map(key => panel?.fields[key]?.current).join()
    function bandSwitch() { return find(host, item => item.checkable && item.Accessible.name === "Prefer the faster band") }
    readonly property var roam: [
        () => { if (pace === "17,180" && word("moves at 79%") && word("2 more access points for this network in range")) at("start") },
        () => click(named("pace:Eager")),
        () => { if (pace === "10,60" && word("moves at 72%")) at("eager") },
        // One Undo takes back both numbers of a choice.
        () => undo(),
        () => { if (pace === "17,180") at("start") },
        () => click(word("Fine tune   ›")),
        () => click(named("tune:roam.cooldown")),
        () => { if (pace === "17,300" && !panel.picked) at("five") },
        () => click(named("pace:Stay put")),
        () => { if (pace === "30,600") at("stay") },
        () => click(bandSwitch()),
        () => {
            if (now("roam.bands") !== "signal") return
            const saved = studio.page
            const option = studio.options(saved).find(o => o.key === "roam.bands")
            const source = option.source
            option.source = "pending"
            studio.page = Object.assign({}, saved, {facts_pending: true})
            studio.revision++
            Qt.callLater(() => {
                const control = bandSwitch()
                if (!control || control.checked || control.enabled) return fail("band switch during refresh")
                option.source = source
                studio.page = saved
                studio.revision++
                at("signal")
            })
        },
        () => undo(),
        () => { if (now("roam.bands") === "higher") at("stay") },
        // What Roam says is read again after each choice.
        () => { if (panel.live.asked >= 5) at("read") }
    ]
    Timer {
        id: stop
        interval: 70; repeat: true; running: true
        onTriggered: {
            if (++journey.ticks > 1800) return fail("timeout")
            if (journey.rest-- > 0 || !studio.pages.length || host.writing || studio.page.facts_pending) return
            if (!(panel?.said || panel?.live) || !still) return
            const steps = journey[route]
            if (step < steps.length) return steps[step]()
            console.log("OWN_PASS")
            stop.stop()
            Qt.quit()
        }
    }
}
