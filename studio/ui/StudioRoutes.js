.pragma library
.import "Nav.js" as Nav
.import "SearchWords.js" as Words

// Toggles has these too, with editors of their own. Every other setting comes from a page file,
// which also says the window it is in.
const links = [
    {title:"Toggles", subtitle:"System settings", icon:"toggles", args:["toggles"]},
    {title:"Hardware", subtitle:"Displays", icon:"hardware", args:["hardware","displays"], words:"screens monitors arrange position dock resolution refresh rate zoom scale mirror extend identify laptop screen off"},
    {title:"Hardware", subtitle:"Fit to TV", icon:"hardware", args:["hardware","fit-tv"], words:"television HDMI overscan underscan cut off cropped edges whole desktop games"},
    {title:"Hardware", subtitle:"Devices", icon:"hardware", args:["hardware"], words:"printer printing keyboard mouse camera microphone dock monitor display ethernet usb"},
    {title:"Toggles", subtitle:"Wi-Fi", icon:"wifi", args:["toggles","wifi"], words:"wireless network internet password"},
    {title:"Toggles", subtitle:"Bluetooth", icon:"bluetooth", args:["toggles","bluetooth"], words:"headset pairing controllers"},
    {title:"Toggles", subtitle:"Mixer", icon:"boombox", args:["toggles","mixer"], words:"audio device app volume"},
    {title:"Toggles", subtitle:"Caps Lock", icon:"caps", args:["toggles","caps"], words:"keyboard"},
    {title:"Toggles", subtitle:"Shortcuts", icon:"caps", args:["toggles","shortcuts"], words:"bindings keybinds"},
    {desktop:true, title:"Toggles", subtitle:"Notifications", icon:"notices", args:["toggles","notifications"], words:"rules filter alerts history quiet time"},
    {desktop:true, title:"Toggles", subtitle:"Popups", icon:"notices", args:["toggles","osd"], words:"brightness volume screen indicator"},
    {desktop:true, title:"Toggles", subtitle:"Launcher", icon:"caps", args:["toggles","launcher"], words:"app grid usage"},
    {title:"Toggles", subtitle:"Afterglow", icon:"zone", args:["toggles","afterglow"], words:"warm screen"}
]
function clean(value) {
    return String(value ?? "").toLowerCase().replace(/[\s_,./·:–—‐‑-]+/g, "")
}
function matches(fields, tokens) {
    const text = clean(fields.join(" "))
    return tokens.every(term => text.includes(term))
}
// Both Bouncer pages use their original editors, including the Toggles prompts.
const lockShortcuts = ["bouncer.slide_text", "bouncer.background", "password.password.lock", "password.password.login"]
// A setting keeps its owner's name wherever it is shown.
function optionId(page, setting) {
    return setting.owner ? setting.key : page.id + "." + setting.key
}
// The words a page goes by.
function called(page) {
    const info = Nav.info(page)
    return [info[1], info[2], page.id, page.title].concat(page.navigation?.aliases || [], Words.pages[page.id] || [])
}
function has(page, key) {
    return (page.sections || []).some(s => (s.options || []).some(o => o.key === key))
}
// `pages` is what this window shows. `elsewhere` is what the other one has: a search finds both.
// `absent` is what this PC has no hardware for: a row that says why, and opens nothing.
function index(pages, query, pageId, elsewhere = [], desktopSettings = false, absent = []) {
    const raw = String(query).replace(/[?!,]/g, "").replace(/['’]s\b/gi, "")
    const tokens = raw.split(/\s+/).map(clean).filter(Boolean)
    const keywords = tokens.filter(t => !Words.filler.includes(t))
    // Single words and names made entirely of filler still work.
    const terms = keywords.length ? keywords : tokens
    const needle = terms.join("")
    const original = clean(query)
    // "Make the bar transparent" and "transparent bar" have the same owner.
    const ordered = terms.slice().sort().join(" ")
    function owns(words) {
        return words.some(w => clean(w) === needle || clean(w) === original
            || (terms.length > 1 && w.split(/\s+/).map(clean).sort().join(" ") === ordered))
    }
    const found = []
    const lockOverview = ["bouncer", "lockscreen"].includes(needle)
    if (!pageId && needle)
        for (const link of links) {
            if (link.desktop && !desktopSettings) continue
            const words = Words.links[link.subtitle] || []
            if (matches([link.title, link.subtitle, link.words].concat(words), terms))
                found.push({link, rank: owns(words) ? 0 : clean(link.subtitle) === needle ? 1 : 5})
        }
    if (!pageId && needle)
        for (const page of absent) {
            const words = Words.pages[page.id] || []
            if (matches([page.id, page.title, page.subtitle, page.words].concat(words), terms))
                found.push({link: {title:page.title, subtitle:page.subtitle, icon:page.id, words:page.why},
                            rank: (owns(words) ? -3 : 0) - lockShortcuts.length})
        }
    // A page's own name offers the page before any of its settings.
    const all = pageId ? pages : pages.concat(elsewhere)
    if (!pageId && needle.length > 1)
        for (const page of all) {
            const info = Nav.info(page)
            const own = [info[1], info[2], info[1] + " " + info[2], page.title, page.id].map(clean)
            for (const alias of page.navigation?.aliases || [])
                own.push(clean(alias),clean(info[1] + " " + alias))
            const owner = owns(Words.pages[page.id] || [])
            const setting = Nav.pageOption(page)
            const exact = own.includes(needle) || own.includes(original)
            // "Big Bro voice" names a control even though it also begins
            // the combined page title "Big Bro · Voice and tools".
            const prefix = needle.length > 2 && own.some(name => name.startsWith(needle))
                && !Object.keys(Words.controls).some(key => key.startsWith(page.id + ".") && owns(Words.controls[key]))
            if (setting && (owner || exact || prefix)) {
                // Whole pages precede the lock screen shortcuts, even on a tie between pages.
                const rank = (owner ? -3 : exact ? -2 : -1) - lockShortcuts.length
                found.push({page, setting, group:"", choice:null, id:page.id, whole:true, rank})
            }
        }
    for (const page of all) {
        if (pageId && page.id !== pageId) continue
        if (needle && page.bar_pieces && pages.includes(page)) {
            const setting = Nav.pageOption(page)
            for (const [piece, part] of Object.entries(page.bar_pieces)) {
                const names = [piece, part.title, part.title+" piece", part.title+" meter", "bar "+part.title]
                const look = Object.values(part.looks).find(label => owns([part.title+" "+label, label]))
                if (setting && (owns(names) || look))
                    found.push({page, setting, piece, group:look || "The bar", subject:part.title,
                                id:page.id+".piece."+piece, rank:owns(names) || owns([part.title+" "+look]) ? 1 : 4})
            }
        }
        for (const group of page.sections || []) {
            for (const setting of group.options || []) {
                const key = setting.owner ? setting.key.slice(setting.owner.length + 1) : setting.key
                // A borrowed setting that is still on its owner's page answers from there.
                if (setting.owner && !pageId && all.some(p => p.id === setting.owner && has(p, key))) continue
                const belongs = Nav.belongs(page, setting, group)
                const id = optionId(page, setting)
                const homes = [page].concat(setting.lender || [])
                const names = [].concat(...homes.map(called))
                // The previous browser also searched the descriptions under each tile.
                // Include nested editors so a meter name or display field finds its owner.
                const nav = homes[homes.length - 1].navigation
                const aliases = nav?.settingAliases?.[key] || []
                const words = Words.controls[id] || []
                const direct = owns(words)
                const items = setting.choices || []
                const choice = needle && !direct ? items.find(c => [c.label,c.value].concat(c.aliases || []).some(s => clean(s) === needle))
                    || items.find(c => matches([c.label,c.value],terms))
                    || items.find(c => matches([c.help],terms)) : null
                const fields = names.concat([id, group.title, belongs?.name, setting.label, setting.short_label, setting.blank, setting.help],
                    aliases, words, nav?.earlierHelp?.[key], setting.zero, setting.aliases || [],
                    items.map(c => [c.label,c.value,c.help].concat(c.aliases || []).join(" ")),
                    (setting.entries || []).map(e => [e.label,e.value].concat(e.aliases || []).join(" ")),
                    (setting.fields || []).map(f => [f.name,f.label].concat(f.choices || []).join(" ")))
                if (needle && !matches(fields,terms)) continue
                const shortcut = lockOverview ? lockShortcuts.indexOf(id) : -1
                const known = [setting.label, setting.key].concat(aliases, setting.aliases || [], words)
                // "his head" names the page and the setting between them.
                const both = terms.length > 1 && matches(names.concat(known), terms) && terms.some(t => clean(known.join(" ")).includes(t))
                const rank = shortcut >= 0 ? shortcut - lockShortcuts.length
                    : !needle || direct || clean(id) === needle ? 0
                    : original !== needle && known.some(s => clean(s) === original) ? 1
                    : clean(setting.label) === needle || aliases.concat(setting.aliases || []).some(a => clean(a) === needle) ? 1
                    : choice && [choice.label, choice.value].concat(choice.aliases || []).some(v => clean(v) === needle) ? 2
                    : names.some(s => clean(s) === needle) && Nav.featuredOptions[page.id] === key ? 3
                    : both ? 3
                    : matches([setting.label,setting.key],terms) ? 4 : choice ? 5
                    : matches(names,terms) ? 6 : 7
                // "Meters" also matches "meter styles" in the first layout's
                // help. Only a layout name should override the owner's reading.
                const layout = id === "topshelf.meter_layout" && needle
                const named = layout && choice && matches([choice.label, choice.value], terms)
                const row = {page, setting, group:group.title, part:group.part || "", grouped:!!group.for, belongs, choice, id, rank}
                if (layout && !named) {
                    row.choice = null
                    row.activeLayout = Nav.currentChoice(setting)
                }
                found.push(row)
            }
        }
    }
    // Qt does not keep the order of equal rows. Of two equal finds, the one that counts now comes first.
    found.forEach((row, at) => row.at = at)
    const waits = row => needle && row.belongs && !row.belongs.counts ? 1 : 0
    return found.sort((a,b) => a.rank-b.rank || waits(a)-waits(b) || a.at-b.at)
}

// Game sounds is a grouped write, not a master mute. Use the three
// effective switches for display, including the independent overrides.
function arcadeAudio(page) {
    if (page?.id !== "arcade" || page.facts_pending || page.fact_error) return null
    const options = (page.sections || []).reduce((all,s) => all.concat(s.options || []), [])
    const get = key => options.find(o => o.key === "arcade." + key)
    const volume = get("cartridges.volume")
    const games = get("sound")?.current
    const survivors = get("survivors.sound")?.current
    const cartridges = get("cartridges.sound")?.current
    if (![games,survivors,cartridges].every(v => typeof v === "boolean") ||
            typeof volume?.current !== "number") return null
    return {games, survivors, cartridges, volume, mixed:games !== survivors || games !== cartridges}
}

// Whose choice a setting is: a person's own, the Deck's, or nothing to say.
function source(page, setting) {
    if (setting.source === "pending" || page.facts_pending) return "Loading…"
    if (setting.source === "failed" || page.fact_error || page.id === "longboard" && setting.key === "name") return ""
    if (setting.source === "local" || setting.inherited_default === false) return "Yours"
    if (setting.source === "deck" || setting.scope === "deck") return "From the Deck"
    return ""
}
function preview(studio, row) {
    if (!row?.setting) return ""
    if ((row.featured || row.whole || row.piece) && row.page.one_page?.poster)
        return studio.localUrl(studio.rootPath + "/" + row.page.one_page.poster)
    const choice = row.choice || Nav.currentChoice(row.setting) || row.setting.choices?.[0]
    const art = choice?.preview || row.setting.preview || {}
    return studio.localUrl(art.idle || art.image || choice?.waveform?.image || art.strip)
}
