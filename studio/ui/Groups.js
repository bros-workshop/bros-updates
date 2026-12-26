.pragma library

// How the list beside the editor is put together, for a page where a pick decides which settings count.
//   pinned   settings that always count, few enough to stay in view above the rest
//   lead     the picked thing, when its choice has a symbol and a color of its own
//   entries  everything that scrolls: rows, headings, the picked thing's settings, then one group of the rest
// Every row of the page is in here, whatever is picked.
const PINNED = 3

function things(rows) {
    // The settings of each choice, in the page's order.
    const found = []
    for (const row of rows) {
        let thing = found.find(t => t.id === row.belongs.id)
        if (!thing) found.push(thing = Object.assign({rows: []}, row.belongs))
        thing.rows.push(row)
    }
    return found
}
function lines(thing) {
    // One thing's rows under its own sub-headings.
    const out = []
    let part = ""
    for (const row of thing.rows) {
        // A group's title only names a part of the thing when the whole group is the thing's.
        const heading = row.part || (!row.grouped || thing.name.startsWith(row.group) || thing.title !== undefined ? "" : row.group)
        if (heading !== part) {
            part = heading
            if (part) out.push({kind: "part", id: "part:" + thing.id + part, text: part, color: thing.color})
        }
        out.push({kind: "row", id: row.id, row, color: thing.color, inside: true})
    }
    return out
}
function arrange(page, rows, opened, here) {
    if (Array.isArray(page?.pinned)) return dressing(page, rows, opened, here)
    const counting = rows.filter(r => !r.belongs || r.belongs.counts)
    const waiting = things(rows.filter(r => r.belongs && !r.belongs.counts))
    const own = things(counting.filter(r => r.belongs && r.belongs.color))
    const shared = counting.filter(r => !(r.belongs && r.belongs.color))
    const lead = own[0] || null
    const pinned = (lead || waiting.length) && shared.length <= PINNED ? shared : []
    const entries = []
    let group = null
    const placed = {}
    function place(thing) {
        if (placed[thing.id]) return
        placed[thing.id] = true
        entries.push({kind: "band", id: "band:" + thing.id, thing})
        entries.push(...lines(thing))
    }
    if (pinned.length) own.forEach(place)
    else shared.forEach((row, at) => {
        if (row.group !== group) {
            group = row.group
            if (group) entries.push({kind: "title", id: "title:" + group + at, text: group})
        }
        entries.push({kind: "row", id: row.id, row, color: ""})
        // A picked thing's settings follow the group its pick is in.
        if (shared[at + 1]?.group !== group)
            for (const thing of own)
                if (shared.some(r => r.group === group && r.setting.key === thing.key)) place(thing)
    })
    own.forEach(place)
    if (waiting.length) {
        const open = !!opened
        entries.push({kind: "rest", id: "rest", text: page?.others || "Not in use now", things: waiting, open})
        if (open) for (const thing of waiting) {
            const here = opened === thing.id
            entries.push({kind: "thing", id: "thing:" + thing.id, thing, open: here})
            if (here) entries.push(...lines(thing))
        }
    }
    return {pinned, lead, waiting, entries}
}
// A page that names its `pinned` picks: those stay on top, then the settings of the one in hand, then one closed group
// with everything else, a line for each part of the page.
function dressing(page, rows, opened, here) {
    const pinned = page.pinned.map(key => rows.find(r => r.setting.key === key)).filter(Boolean)
    const parts = []
    for (const row of rows) {
        if (pinned.includes(row)) continue
        const home = row.belongs?.title !== undefined ? Object.assign({}, row.belongs, {key: row.belongs.lead, name: row.belongs.pick})
            : row.belongs?.color ? row.belongs
            : {id: "part:" + (row.home || row.group), name: row.home || row.group, mark: "", color: "", counts: true}
        let part = parts.find(t => t.id === home.id)
        if (!part) parts.push(part = Object.assign({rows: []}, home))
        part.rows.push(row)
    }
    const hand = parts.find(t => t.rows.some(r => r.setting.key === here))
    // The pick in hand leads with its settings: Burn on Closing. One without settings still leads: Portal on Opening.
    const about = pinned.map(r => r.setting).find(o => o.key === here || o.key === hand?.key)
    const lead = parts.filter(t => t === hand || t.counts && about && t.key === about.key).sort((a, b) => (b === hand) - (a === hand))
    for (const value of about ? [].concat(about.current ?? []) : []) {
        const pick = about.choices?.find(c => c.value === value)
        if (pick?.mark && !lead.some(t => t.title !== undefined || t.name === pick.label))
            lead.push({id: about.key + "=" + value, key: about.key, name: pick.label, mark: pick.mark, color: pick.color, counts: true, rows: []})
    }
    const entries = []
    for (const thing of lead) entries.push({kind: "band", id: "band:" + thing.id, thing}, ...lines(thing))
    const waiting = parts.filter(t => !lead.includes(t)).map(t => t.title ? Object.assign({}, t, {name: t.title}) : t)
    const direct = waiting.length === 1 && !waiting[0].mark && !waiting[0].color
    if (waiting.length) {
        const open = !!opened
        entries.push({kind: "rest", id: "rest", text: page.others || "Everything else", things: waiting, open})
        // One plain group needs no line of its own under the closed one.
        if (open && direct) entries.push(...lines(waiting[0]).map(e => Object.assign(e, {inside: false})))
        else if (open) for (const thing of waiting) {
            const mine = opened === thing.id
            entries.push({kind: "thing", id: "thing:" + thing.id, thing, open: mine})
            if (mine) entries.push(...lines(thing))
        }
    }
    return {pinned, lead: lead[0] || null, waiting, entries, direct}
}
