import QtQuick
import QtTest
import Quickshell

// Mounted only in the nested test copy of the application.
Item {
    id: audit
    required property var app
    required property var grid
    required property var scroll
    required property var frame
    property var queue: []
    property int offset: 0
    readonly property string pageFilter: Quickshell.env("STUDIO_AUDIT_PAGE") || ""
    readonly property var keys: (Quickshell.env("STUDIO_AUDIT_KEYS") || "").split(",").filter(Boolean)
    property int shard: Number(Quickshell.env("STUDIO_SHARD"))
    property int shards: Number(Quickshell.env("STUDIO_SHARDS"))
    property var subject
    property double started: 0
    readonly property bool latencyOnly: Quickshell.env("STUDIO_LATENCY") === "1"
    property int inspected: 0
    property int painted: -1
    TestEvent { id: events }

    function fail(message) {
        console.error("HOVER_FAIL", message, JSON.stringify([app.page.id, app.option.key, subject?.value]))
        Qt.quit()
    }
    Timer {
        interval: audit.latencyOnly ? 30 : 200
        repeat: true
        running: true
        onTriggered: {
            if (!app.pages.length) return
            if (!audit.queue.length && !audit.offset) {
                // Search briefly to populate every dynamic provider.
                if (!app.searchingForAudit) {
                    app.beginAuditSearch()
                    return
                }
                if (app.providerJobs || app.providers.length) return
                const work = []
                let seq = 0
                for (const p of app.pages.filter(x => !audit.pageFilter || x.id === audit.pageFilter)) for (const o of app.options(p).filter(o => !audit.keys.length || audit.keys.includes(o.key)))
                    for (const c of o.choices || [])
                        if ((!audit.latencyOnly || c.waveform || c.preview?.image || c.preview?.idle) &&
                            seq++ % audit.shards === audit.shard) work.push([p,o,c])
                console.log("HOVER_COUNT", work.length)
                audit.queue = work
                app.endAuditSearch()
            }
            if (audit.subject || positioning.running) return
            if (audit.offset >= audit.queue.length) {
                console.log("HOVER_DONE", audit.inspected)
                Qt.quit()
                return
            }
            const [p,o,c] = audit.queue[audit.offset++]
            app.home = false
            app.choose(p,o)
            audit.subject = c
            positioning.start()
        }
    }
    Timer {
        id: positioning
        interval: 60
        onTriggered: {
            const index = app.option.choices.findIndex(c => c.value === audit.subject.value)
            grid.positionViewAtIndex(index, GridView.Contain)
            grid.forceLayout()
            const item = grid.itemAtIndex(index)
            if (!item) return audit.fail("missing tile")
            scroll.contentY = Math.max(0, Math.min(scroll.contentHeight-scroll.height, grid.y))
            events.mouseMove(scroll, 1, 1, -1, Qt.NoButton, Qt.NoModifier)
            audit.started = Date.now()
            events.mouseMove(item, item.width/2, item.height/2, -1, Qt.NoButton, Qt.NoModifier)
            // Qt's synthetic pointer can remain on an unmoved tile across model swaps.
            if (!item.hovered) return audit.fail("tile did not receive hover")
            if (app.shown.value !== audit.subject.value) return audit.fail("wrong initial subject")
            audit.painted = -1
            samples.restart()
        }
    }
    Timer {
        id: samples
        interval: 10
        repeat: true
        onTriggered: {
            const elapsed = Date.now()-audit.started
            if (app.shown.value !== audit.subject.value) return audit.fail("subject changed")
            if (audit.painted < 0 && frame.posterReady) audit.painted = elapsed
            if (audit.latencyOnly) {
                if (audit.painted < 0 && elapsed < 2000) return;
            } else if (elapsed < 3000) return
            const poster = app.shown.waveform?.image || app.preview.idle || app.preview.image
            if (poster && !app.renderImage && !app.soundPreview.image && !app.shown.waveform &&
                    app.still !== app.localUrl(poster)) return audit.fail("wrong final poster")
            if (poster && !frame.posterReady) return audit.fail("poster failed to decode")
            console.log("HOVER_RESULT", JSON.stringify([app.page.id, app.option.key, audit.subject.value, elapsed, audit.painted]))
            audit.inspected++
            stop()
            audit.subject = null
        }
    }
}
