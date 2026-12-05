.pragma library
const groups = ["Look","Motion","Shell","Sound","System"]
const areas = {
    longboard:["Look","Decks","LongBoard","palette"], wallpapers:["Look","Wallpapers","LongBoard","wallpaper"],
    windows:["Look","Windows","","windows"],fonts:["Look","Fonts and icons","Fit","brush"],fit:["Look","Cursor","Fit","cursor"],cursor:["Look","Cursor","Fit","cursor"],fluid:["Look","Plasma","Fluid","water"],
    drip:["Motion","Effects","Drip","flame"],kickflip:["Motion","Cube","Kickflip","cube"],zone:["Motion","Screensaver","Zone","moon"],
    topshelf:["Shell","Bar","Top Shelf","layout-navbar"],bouncer:["Shell","Lock screen","Bouncer","lock"],peaceout:["Shell","Power menu","Peace Out","power"],
    dropin:["Shell","Boot","Drop In","rocket"],boombox:["Sound","Sounds","Boombox","wave-sine"],
    lingo:["System","Terminal","Lingo","terminal"],core:["System","Updates","Core","cog"],send:["System","Power saving","Send","bolt"]
}
const featuredOptions = {
    longboard: "name",
    wallpapers: "wallpaper.deck",
    drip: "open_pool",
    bouncer: "background",
    boombox: "pack",
    fit: "look"
}
function info(p) {return areas[p.id] || ["System",p.title||"", "",p.icon||"cog"]}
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
