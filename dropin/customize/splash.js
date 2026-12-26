.pragma library

// Runs the boot splash's own script (plymouth/hyprbro.script.in) for SplashStage.qml. Plymouth's script language is close
// to JavaScript: this changes the few words that differ and gives it the objects Plymouth gives it.

function every(what, text) {
    const found = []
    for (let m; (m = what.exec(text));) found.push(m)
    return found
}

function translate(source) {
    const strings = []
    let code = source.replace(/"(?:[^"\\]|\\.)*"|#[^\n]*/g, m => m[0] === "#" ? "" : "\u0001" + (strings.push(m) - 1) + "\u0001")
    const outer = new Set(), hashes = new Set(), grids = new Set()
    // `global.NAME` is the script's own variable from inside a function.
    code = code.replace(/\bglobal\.(\w+)/g, (m, name) => { outer.add(name); return name })
    for (const m of every(/\b([a-z_]\w*)((?:\.\w+)*)(\[[^\]]*\])(\[[^\]]*\])?\s*=(?!=)/gi, code)) (m[4] ? grids : hashes).add(m[1] + m[2])
    const parts = code.split(/\bfun\s+(?=\w+\s*\()/)
    const assigned = text => every(/(?:^|[^.\w\]])([a-zA-Z_]\w*)\s*(?:=(?!=)|\+\+|--)/g, text).map(m => m[1])
    let top = parts[0]
    const functions = []
    for (const part of parts.slice(1)) {
        // The body ends where its first brace closes. What follows runs once, like the rest of the script.
        let at = part.indexOf("{"), deep = 0, end = at
        for (; end < part.length; end++) {
            if (part[end] === "{") deep++
            else if (part[end] === "}" && !--deep) break
        }
        const [, name, taken] = part.match(/^(\w+)\s*\(([^)]*)\)/)
        functions.push({name, taken: taken.split(",").map(s => s.trim()).filter(Boolean), body: part.slice(at + 1, end)})
        top += part.slice(end + 1)
    }
    for (const name of assigned(top)) outer.add(name)
    for (const path of [...hashes, ...grids]) if (path.includes(".")) hashes.add(path.split(".")[0])
    for (const m of every(/\b([a-z]\w*)\.\w+\s*=(?!=)/g, top)) hashes.add(m[1])
    const local = new Set()
    let text = ""
    for (const f of functions) {
        // A name a function gives a value to is its own, unless the script has one like it.
        const own = Array.from(new Set(assigned(f.body))).filter(n => !outer.has(n) && !f.taken.includes(n))
        const inside = Array.from(hashes).filter(n => !n.includes(".") && !outer.has(n) && new RegExp("(^|[^.\\w])" + n + "\\[[^\\]]*\\]\\s*=(?!=)").test(f.body))
        inside.forEach(n => local.add(n))
        const names = own.concat(inside).filter((n, i, all) => all.indexOf(n) === i)
        text += "function " + f.name + "(" + f.taken.join(", ") + ") {"
            + (names.length ? "var " + names.map(n => inside.includes(n) ? n + " = {}" : n).join(", ") + ";" : "") + f.body + "}\n"
    }
    const roots = new Set([...outer, ...hashes, ...grids].map(n => n.split(".")[0]).filter(n => !local.has(n)))
    const made = Array.from(roots, n => hashes.has(n) || grids.has(n) ? n + " = " + (grids.has(n) ? "grid()" : "{}") : n)
    const deeper = [...hashes, ...grids].filter(n => n.includes(".")).map(n => n + " = " + (grids.has(n) ? "grid()" : "{}") + ";").join("")
    return ("var " + made.join(", ") + ";" + deeper + text + top).replace(/\u0001(\d+)\u0001/g, (m, i) => strings[i])
}

// `screen` makes the sprites and measures words; `sizes` has every picture's own size.
function start(source, screen, act) {
    const calls = {}
    const whole = v => Math.trunc(v)
    function picture(it) {
        it.GetWidth = () => it.w
        it.GetHeight = () => it.h
        it.Scale = (w, h) => picture(Object.assign({}, it, {w: whole(w), h: whole(h)}))
        it.Tile = (w, h) => picture(Object.assign({}, it, {tile: [it.w, it.h], w: whole(w), h: whole(h)}))
        // A piece of a picture, and a piece of that.
        it.Crop = (x, y, w, h) => picture(Object.assign({}, it, {cut: [whole(x) + (it.cut?.[0] ?? 0), whole(y) + (it.cut?.[1] ?? 0)], w: whole(w), h: whole(h)}))
        it.Rotate = a => picture(Object.assign({}, it, {turn: a}))
        return it
    }
    const Image = name => screen.sizes[name] ? picture({name, w: screen.sizes[name][0], h: screen.sizes[name][1]}) : null
    Image.Text = (words, r, g, b, a, font) => {
        const [, family, size, px] = (font || "Sans 12").match(/^(.*?)\s*([\d.]+)(px)?$/)
        const word = {words: String(words), color: Qt.rgba(r, g, b, a), family, size: px ? Number(size) : Number(size) * 96 / 72}
        return picture(Object.assign(word, screen.measure(word)))
    }
    const Sprite = image => {
        const it = screen.sprite(image || null)
        return {SetImage: v => it.image = v, GetImage: () => it.image, SetX: v => it.x = v, SetY: v => it.y = v, SetZ: v => it.z = v,
            GetX: () => it.x, GetY: () => it.y, SetOpacity: v => it.opacity = Math.max(0, Math.min(1, v)), GetOpacity: () => it.opacity}
    }
    const Numbers = {Pi: Math.PI, Int: whole, Abs: Math.abs, Sin: Math.sin, Cos: Math.cos, Sqrt: Math.sqrt, Random: Math.random,
        Min: Math.min, Max: Math.max, Clamp: (v, low, high) => Math.max(low, Math.min(high, v))}
    const Words = value => {
        const text = value === undefined || value === null ? "" : String(value)
        return {Length: () => text.length, CharAt: i => i < text.length ? text[i] : Symbol(), SubString: (a, b) => text.slice(a, Math.max(a, b))}
    }
    const Plymouth = {GetMode: () => "boot", SetRefreshRate: rate => calls.rate = rate}
    for (const name of ["Refresh", "BootProgress", "UpdateStatus", "RootMounted", "DisplayPassword", "DisplayQuestion", "DisplayPrompt",
        "DisplayNormal", "DisplayHotplug", "DisplayMessage", "HideMessage", "SystemUpdate", "Quit"]) Plymouth["Set" + name + "Function"] = f => calls[name] = f
    const Window = {GetWidth: i => i ? 0 : screen.width, GetHeight: i => i ? 0 : screen.height,
        SetBackgroundTopColor: (r, g, b) => screen.color = Qt.rgba(r, g, b, 1), SetBackgroundBottomColor: () => {}}
    const grid = () => new Proxy({}, {get: (o, k) => k in o ? o[k] : o[k] = {}})
    calls.rate = 50
    const code = translate(source).replace(/cfg\.fixed_act = [^;]*;/, "cfg.fixed_act = " + JSON.stringify(act) + ";")
    new Function("Image", "Sprite", "Math", "String", "Plymouth", "Window", "grid", code)(Image, Sprite, Numbers, Words, Plymouth, Window, grid)
    return calls
}
