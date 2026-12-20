.pragma library
.import "../Nav.js" as Nav
.import "../StudioRoutes.js" as Routes

// Group the installed destinations without merging owners. @ names are
// capabilities from StudioRoutes, never synthetic pages.
const groups = [
    ["Look", "longboard", "wallpapers", "appearance", "windows", "drip", "fit", "mouse", "fluid"],
    ["Desktop", "topshelf", "notices", "@Notifications", "@Popups", "kickflip", "workspaces",
        "@Launcher", "apps", "bruddy", "bigbro", "@Shortcuts", "@Caps Lock", "@Afterglow"],
    ["Away", "bouncer", "password", "zone", "boot", "power"],
    ["This PC", "boombox", "@Mixer", "lift", "saving", "arcade", "lingo", "updates", "privacy",
        "backpack", "windows-files", "@Devices", "@Wi-Fi", "roam", "@Bluetooth", "welcome", "walkthrough", "report"]
]
const keys = {
    topshelf:"meter_layout", bruddy:"enabled", mouse:"effect", lingo:"welcome",
    fit:"look", fluid:"look", appearance:"fit.font_ui", workspaces:"count",
    kickflip:"enabled", bouncer:"background", zone:"saver", drip:"open_pool",
    boot:"dropin.limine.style", boombox:"pack", bigbro:"bigbro.hey_bro",
    windows:"window.rounding", notices:"notices.position", arcade:"arcade.colors",
    walkthrough:"pace", welcome:"route", updates:"update.channel", power:"peaceout.hover"
}
function entries(pages, desktop, product) {
    const rows = {}
    for (const page of pages) {
        const id = page.id, info = Nav.info(page)
        rows[id] = {id, title:Nav.pageTitle(page), brand:info[1], subtitle:info[2],
                    icon:id, away:Routes.hosted(page)!==product.toLowerCase()}
    }
    for (const link of Routes.links) {
        if (link.desktop && !desktop || link.args.length===1 && link.args[0]==="toggles") continue
        const id = "@"+link.subtitle
        rows[id] = {id, title:Nav.title(link.title,link.subtitle), brand:link.title, subtitle:link.subtitle,
                    icon:link.icon, away:true, link}
    }
    return rows
}
function columns(entries, count) {
    const result = Array.from({length:count},()=>[])
    const rest = Object.assign({},entries)
    function append(i, label, ids) {
        const rows = ids.map(id=>entries[id]).filter(Boolean)
        if (!rows.length) return
        result[i].push({header:label}, ...rows)
        for (const row of rows) delete rest[row.id]
    }
    // Balance the short groups against the long ones.
    const order = count===2 ? [0,0,1,1] : [0,1,0,2]
    groups.forEach((group,i)=>{
        const ids = group.slice(1)
        // Include new providers on first install, even before a group is assigned.
        if (i === groups.length-1) ids.push(...Object.keys(rest).filter(id=>!ids.includes(id)))
        append(order[i], group[0], ids)
    })
    return result
}
// Display only. Editors and Undo always use the current model. Carry a
// confirmed value only across an outstanding read, never an error or removal.
function fields(studio, previous = {}) {
    const result = {}
    for (const page of studio.pages) {
        if (page.fact_error) continue
        for (const option of studio.options(page)) {
            const key = page.id+"."+option.key
            if (option.source === "failed") continue
            if (page.facts_pending) {
                if (previous[key]) result[key] = previous[key]
            } else if (option.source !== "pending") {
                result[key] = option
            }
        }
    }
    return result
}
function label(option) {
    if (!option || option.current==null) return ""
    return (option.current==="off"?"Off":Nav.currentLabel(option)).replace(/ · Recommended$/, "")
}
function summary(id, fields, deck) {
    if (id==="longboard") return deck.title || ""
    if (id==="wallpapers") return label(fields["wallpapers.wallpapers.mode"])
    if (id==="kickflip") return fields["kickflip.enabled"]?.current===true?"Cube on":fields["kickflip.enabled"]?.current===false?"Cube off":""
    const value = label(fields[id+"."+keys[id]])
    if (!value) return ""
    if (id==="bigbro") return (fields["bigbro.bigbro.wake_phrase"]?.current||"Hey Bro")+" "+value.toLowerCase()
    if (id==="windows") return "Corners "+value
    return value
}
function artwork(studio, option) {
    if (!option || option.current==null) return ""
    const art = Nav.currentChoice(option)?.preview || option.preview
    return studio.localUrl(art?.idle || art?.image)
}
