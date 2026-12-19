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
    return all.find(o => o.key === (featuredOptions[p.id] || p.main_controls?.[0])) || all.find(o => optionVisible(p, o)) || null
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
function currentLabel(o) {
    if(o.type==="action")return ""
    if(o.map_target==="output") {
        const count = Object.keys(o.current || {}).length
        return count + (count === 1 ? " display" : " displays")
    }
    if(o.type==="map")return Object.keys(o.current||{}).length+" rules"
    if(Array.isArray(o.current)&&o.current.length>1)return o.current.length+" selected"
    if(typeof o.current==="boolean")return o.current?"On":"Off"
    return label(currentChoice(o)?.label??o.current)+(o.unit||"")
}

// Dependent controls retain their saved choice while their parent is inactive.
function optionVisible(page, option) {
    const rule = option.visible_when
    if (!rule) return true
    for (const group of page.sections || []) {
        const parent = (group.options || []).find(o => o.key === rule.key)
        if (parent) {
            const current = parent.current ?? parent.default
            return Array.isArray(rule.values) ? rule.values.includes(current) : current === rule.value
        }
    }
    return false
}
