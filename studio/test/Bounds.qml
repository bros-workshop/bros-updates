import QtQuick
import QtQuick.Controls
import Quickshell

// Injected in a disposable copy only. Traverse actual painted items after layout.
// A Flickable's content can exceed its viewport, but must remain reachable.
Item {
    id: audit
    required property var winRef
    required property var model
    required property var host
    property var dialogs: []
    property var work: []
    property int step: -1
    property var popup
    property bool saving: false
    readonly property string out: Quickshell.env("BOUNDS_OUT")
    function inspect(item, bounds) {
        if (!item.visible || item.opacity < 0.01) return
        const p = item.mapToItem(winRef.contentItem, 0, 0, item.width, item.height)
        const label = item instanceof Text || item instanceof TextInput
        const target = item instanceof AbstractButton || item instanceof MouseArea || item instanceof Slider
        if ((label || target || item instanceof Image) && p.width > 0 && p.height > 0) {
            if (p.x < bounds.x-1 || p.y < bounds.y-1 || p.x+p.width > bounds.x+bounds.width+1 ||
                p.y+p.height > bounds.y+bounds.height+1 || (label && item.contentHeight > p.height+2))
                console.error("BOUNDS_FAIL", work[step].name, item, item.text || "", p, bounds)
        }
        // Only flag avoidable elision. A sibling to the right owns its space.
        if (label && item.truncated && item.parent && item.implicitWidth > item.width + 1) {
            let room = item.parent.width - item.x
            for (const peer of item.parent.children)
                if (peer.visible && peer.x >= item.x + item.width && peer.width > 0 &&
                    peer.y < item.y + item.height && peer.y + peer.height > item.y)
                    room = Math.min(room, peer.x - item.x)
            if (room >= item.implicitWidth + 2)
                console.error("BOUNDS_FAIL", work[step].name, "unnecessary ellipsis", item.text, item.width, room)
        }
        if (item.clip) {
            const x = Math.max(p.x,bounds.x), y = Math.max(p.y,bounds.y)
            bounds = Qt.rect(x,y,Math.min(p.x+p.width,bounds.x+bounds.width)-x,
                                   Math.min(p.y+p.height,bounds.y+bounds.height)-y)
        }
        for (const c of item.children) {
            let b = bounds
            if (item instanceof Flickable && c === item.contentItem) {
                b = Qt.rect(bounds.x,bounds.y,bounds.width,bounds.height)
                if (item.contentHeight > item.height) { b.y -= item.contentY; b.height = item.contentHeight }
                if (item.contentWidth > item.width) { b.x -= item.contentX; b.width = item.contentWidth }
            }
            inspect(c,b)
        }
    }
    function build() {
        const jobs = [{name:"home"}]
        if (model.pages) {
            jobs.push({name:"index", run:()=>host.browse("index")})
            for (const page of model.pages) {
                const option = model.options(page).find(o=>host.route(page,o) === host.product.toLowerCase())
                if (option) jobs.push({name:page.id, page:page.id, run:()=>host.open({page:page,setting:option})})
            }
            if (!host.toggles) {
                jobs.push({name:"per-app",run:()=>{
                    const page = model.pages.find(p=>p.id==="drip")
                    host.open({page:page,setting:model.options(page).find(o=>o.key==="per_app")})
                }})
                jobs.push({name:"app-menu",run:()=>host.editor.rules.auditApps()})
                jobs.push({name:"effects",run:()=>host.editor.rules.auditEffects()})
            }
            jobs.push({name:"actions",run:()=>host.editor.auditMenu})
            for (const d of dialogs) jobs.push({name:d.name,run:()=>d.dialog})
        } else {
            for (const area of ["caps","hardware","afterglow"])
                jobs.push({name:area,run:()=>model.navigate(area)})
            jobs.push({name:"cities",run:()=>host.item.auditPlaces()})
        }
        work = jobs
    }
    Timer {
        running: true; repeat: true; interval: 400
        onTriggered: {
            if (audit.saving) return
            const m = audit.model
            if (audit.step < 0) {
                if (m.pages ? !m.pages.length : !m.catalog.cards) return
                audit.build()
            } else {
                const job = audit.work[audit.step], root = audit.winRef.contentItem
                if (job.page && (!audit.host.editing || !m.page || m.page.id !== job.page))
                    console.error("BOUNDS_FAIL",job.name,"page did not open")
                if (audit.popup && !audit.popup.visible) console.error("BOUNDS_FAIL",job.name,"closed")
                if (!m.pages && m.area !== "home" && !audit.host.item) console.error("BOUNDS_FAIL",job.name,"missing")
                audit.inspect(root, Qt.rect(0,0,root.width,root.height))
                console.log("BOUNDS_VIEW",job.name,root.width,root.height)
                audit.saving = true
                if (!root.grabToImage(g=>{
                    if (!g.saveToFile(audit.out+"/"+job.name+".png")) console.error("BOUNDS_FAIL",job.name,"save")
                    audit.saving=false
                    audit.advance()
                })) { console.error("BOUNDS_FAIL","grab"); Qt.quit() }
                return
            }
            audit.advance()
        }
    }
    function advance() {
        if (popup) popup.close()
        popup = null
        if (++step === work.length) { console.log("BOUNDS_DONE",step); Qt.quit(); return }
        const job = work[step]
        if (job.run) popup = job.run()
        if (popup && !popup.visible) popup.open()
    }
}
