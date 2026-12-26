.pragma library
const groups = ["Look","Motion","Shell","Sound","System"]
const featuredOptions = {
    longboard: "name",
    wallpapers: "wallpaper.deck",
    topshelf: "meter_layout",
    drip: "open_pool",
    bouncer: "background",
    boombox: "pack",
    fit: "look",
    bruddy: "enabled"
}
function info(p) {
    const nav = p.navigation || {}
    return [nav.group || "System", nav.title || p.title || "", nav.subtitle || "", nav.icon || p.icon || "cog"]
}
function title(brand, subtitle) {
    return subtitle && subtitle !== brand ? brand + " · " + subtitle : brand
}
function pageTitle(page) {
    const [, brand, subtitle] = info(page)
    return title(brand, subtitle)
}
// The setting a page opens on.
function pageOption(p) {
    const all = [].concat(...(p.sections || []).map(s => s.options || []))
    return all.find(o => o.key === (p.pinned?.[0] || featuredOptions[p.id] || p.main_controls?.[0])) || all.find(o => optionCounts(p, o)) || null
}
function searchKey(value) {
    // Match Wi-Fi, wifi and Wi Fi, including nonbreaking hyphens in copied names.
    const text = String(value || "").trim().toLowerCase()
    return text.replace(/[\s_\u2010\u2011-]+/g, "") || text
}
function matchRank(p, query) {
    // Page labels outrank incidental mentions in the help for another control.
    const name = info(p)
    const terms = [name[1], name[2], name[1] + " " + name[2], p.title, p.id]
        .concat(p.navigation?.aliases || []).map(searchKey)
    return terms.includes(query) ? 2 : terms.some(term => term.includes(query)) ? 1 : 0
}
function sorted(pages) {return pages.slice().sort((a,b)=>groups.indexOf(info(a)[0])-groups.indexOf(info(b)[0]) || (a.order||0)-(b.order||0))}
function label(v) {return String(v??"").replace(/\bcrt\b/gi,"CRT")}
function currentChoice(o) {
    const value=Array.isArray(o.current)?o.current[0]:o.current
    return (o.choices||[]).find(c=>c.value===value)
}
// The colors a setting holds, as QML writes them. Empty for anything else.
function dots(o) {
    const held = [].concat(o.current ?? []).map(String)
    if (!held.length || !held.every(c => /^#[\da-f]{6}([\da-f]{2})?$/i.test(c))) return []
    return held.filter(c => !/^#.{6}00$/.test(c)).map(c => "#" + c.slice(7) + c.slice(1, 7))
}
// The word for a look that no pick stands for: a person changed its settings one by one, or the Deck came with its own.
function unmatched(o) {return o.inherited_default?"This Deck's":o.unmatched}
function ownDeck(o) {return !!o.unmatched&&!currentChoice(o)&&!!o.inherited_default&&!o.saved}
// A sound file of your own, and where in it the part starts: /home/me/song.mp3#t=42.5
function soundName(value) {
    const at = /^(.+)#t=([\d.]+)$/.exec(value || ""), name = (at ? at[1] : value || "").split("/").pop()
    return !at ? name || "None" : name + ", from " + Math.floor(at[2]/60) + ":" + String(Math.floor(at[2]%60)).padStart(2, "0")
}
function currentLabel(o) {
    if(o.type==="action")return ""
    if(o.picker==="sound")return soundName(o.current)
    if(o.blank&&!o.current?.length)return o.blank
    if(/^#[\da-f]{6}00$/i.test(o.current))return "None"
    if(o.map_target==="output") {
        const count = Object.keys(o.current || {}).length
        return count + (count === 1 ? " display" : " displays")
    }
    if(o.type==="map")return Object.keys(o.current||{}).length+" rules"
    if(o.each&&Array.isArray(o.current))return o.current.length+" "+o.each
    if(Array.isArray(o.current)&&o.current.length>1)return o.current.length+(/^#/.test(o.current[0])?" colors":" selected")
    if(o.current&&typeof o.current==="object"&&!Array.isArray(o.current))return Object.keys(o.current).length?"Custom":""
    if(typeof o.current==="boolean")return currentChoice(o)?.label||(o.current?"On":"Off")
    if(o.current==="custom"&&!currentChoice(o))return "Custom"
    if(o.unmatched&&!currentChoice(o))return o.saved?o.unmatched:unmatched(o)
    if(typeof o.current==="number"&&!currentChoice(o))return amount(o, o.current)
    return label(currentChoice(o)?.label??o.current)+(o.unit||"")
}
// A number as a person says it: 300 s is 5 min, 0 is what it stands for on this setting (`zero`), and a setting that is
// stored as a part of one is a percentage (`show: "%"`).
function amount(o, value) {
    if(value===0&&o.zero)return o.zero
    if(o.each)return value+" "+(value===1?o.each.replace(/s$/,""):o.each)
    if(o.show==="%")return Math.round(value*100)+"%"
    const n = Number(Number(value).toPrecision(9))
    if((o.unit||"").trim()!=="s"||n<60)return n+(o.unit||"")
    const h = Math.floor(n/3600), m = Math.floor(n%3600/60), s = Math.round(n%60)
    return [h?h+" h":"", m?m+" min":"", s?s+" s":""].filter(Boolean).join(" ")
}
// Where a number sits on its slider. Most run evenly. `stops` gives each useful value a notch, so a minute and four
// hours both fit; a number between two stops sits between them.
function place(o, value) {
    const stops = o.stops, exact = stops?.indexOf(value)
    if(!stops||exact>=0)return stops?exact:value
    const next = stops.findIndex(x=>x>value)
    return next<0?stops.indexOf(Math.max(...stops)):next===0?0:next-1+(value-stops[next-1])/(stops[next]-stops[next-1])
}
function at(o, place) {return o.stops?o.stops[Math.max(0,Math.min(o.stops.length-1,Math.round(place)))]:place}

// Some settings only count under one choice of another setting: Hellfire's flames while Hellfire is the effect.
// A section or a single control says so with `for: {key, value}` (or `values`). Such a setting is never hidden.
// It leads while its choice is picked, and waits in one closed group at the end of the list while it is not.
function sectionOf(page, option) {
    return (page.sections || []).find(s => (s.options || []).some(o => o.key === option.key))
}
function holds(parent, rule) {
    if (!parent) return false
    const now = parent.current ?? parent.default
    const values = Array.isArray(rule.values) ? rule.values : [rule.value]
    // A pool plays every one of its picks.
    return Array.isArray(now) ? values.some(v => now.includes(v)) : values.includes(now)
}
const sounds = "Sounds (*.mp3 *.m4a *.m4b *.mp4 *.aac *.ogg *.oga *.opus *.flac *.wav *.aiff *.aif *.wma *.webm *.mka *.caf)"
function sentence(text) {
    // Help written as a fragment still starts like a sentence where it stands on its own.
    return text ? text[0].toUpperCase() + text.slice(1) : ""
}
// What a setting belongs to, or null for one that always counts.
// A section can also hold the settings of one pick, whatever that is: `with: KEY`. They wear its symbol and color.
function belongs(page, option, section) {
    const home = section || sectionOf(page, option)
    const rules = [home?.for, option.for].filter(Boolean)
    const lead = option.with || home?.with
    if (!rules.length && !lead) return null
    const all = [].concat(...(page.sections || []).map(s => s.options || []))
    const found = rules.map(rule => {
        const parent = all.find(o => o.key === rule.key)
        const values = Array.isArray(rule.values) ? rule.values : [rule.value]
        const picks = (parent?.choices || []).filter(c => values.includes(c.value))
        const pick = picks[0]
        const name = typeof values[0] === "boolean" || !pick || picks.length > 2 ? parent?.short_label || parent?.label || rule.key
            : picks.map(c => c.label).join(" or ")
        return {key: rule.key, value: values[0], name, mark: pick?.mark || "", color: pick?.color || "",
            id: rule.key + "=" + values.join("|"), counts: holds(parent, rule)}
    })
    const one = found.find(b => !b.counts) || found[0]
    if (!lead) return one
    const led = all.find(o => o.key === lead), pick = led && currentChoice(led)
    const title = led?.short_label || led?.label || ""
    const whole = {id: lead, lead, title, pick: pick?.label || title, ownDeck: !!led && ownDeck(led),
        mark: pick?.mark || led?.mark || "", color: pick?.color || led?.color || ""}
    // What it waits for is named only while it waits.
    return Object.assign({key: lead, value: undefined, counts: true, name: whole.pick}, one && !one.counts ? one : {}, whole)
}
// Not every setting has a line of its own beside the editor. `"listed": false` is part of another one, which it names in
// `opens`; `"in use"` has a line while it counts. Search still finds both.
function listed(row, here) {
    const rule = row.setting.listed
    return rule === undefined || row.setting.key === here || rule === "in use" && !!row.belongs?.counts
}
// What the page's stage does to show this setting: "open", "close", "swoop", "turn", or nothing when it just stands there.
function plays(page, option) {
    return option.plays ?? sectionOf(page, option)?.plays ?? page.plays ?? ""
}
// A picture to stand behind the sample windows, for what shows only when there is something to look through.
function behind(page, option) {
    return sectionOf(page, option)?.behind || ""
}
// Does another setting count, or not, because of this one?
function decides(page, option) {
    return !Number.isFinite(option.current)
        || (page.sections || []).some(s => [s].concat(s.options || []).some(x => x.for?.key === option.key))
}
function optionCounts(page, option, section) {return belongs(page, option, section)?.counts ?? true}
