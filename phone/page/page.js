"use strict"
const $ = id => document.getElementById(id)
const agent = navigator.userAgent, touchMac = /Macintosh/.test(agent) && navigator.maxTouchPoints > 1
const kind = /iPhone|iPod/.test(agent) ? "iphone" : /iPad/.test(agent) || touchMac ? "ipad" : /Android/.test(agent) ? "android" : "phone"
const apple = kind === "iphone" || kind === "ipad"
const device = { iphone: "iPhone", ipad: "iPad", android: "Android phone", phone: "Phone" }[kind]
const random = n => crypto.getRandomValues(new Uint8Array(n))
const hex = n => Array.from(random(n), b => b.toString(16).padStart(2, "0")).join("")
const letters = location.hash.slice(1).replace(/-/g, "+").replace(/_/g, "/")
let code = null
try { code = Uint8Array.from(atob(letters), c => c.charCodeAt(0)) } catch (e) {}
const base = location.pathname.replace(/\/$/, "")
let me
try { me = sessionStorage.me = sessionStorage.me || hex(16) } catch (e) { me = hex(16) }   // A reload is still the same phone.

class Lost extends Error {}      // The PC didn't answer. Everything waits and goes on from here.
class Problem extends Error {}   // It answered, and said no.
let line = null                  // { name, up, down, piece } while the PC hears us
let number = 0
let kept = false

async function post(path, body, patience) {
    const timer = new AbortController(), alarm = setTimeout(() => timer.abort(), patience)
    try {
        const reply = await fetch(base + "/" + path, { method: "POST", body, signal: timer.signal, cache: "no-store", credentials: "omit" })
        if (!reply.ok) throw new Lost()
        return new Uint8Array(await reply.arrayBuffer())
    } catch (e) {
        throw new Lost()
    } finally { clearTimeout(alarm) }
}

async function hello() {
    const salt = random(16), first = Sealed.subkey(code, salt)
    const body = Sealed.seal(first, 0, Sealed.pack({ me, kind, name: device }))
    const whole = new Uint8Array(16 + body.length)
    whole.set(salt); whole.set(body, 16)
    const reply = await post("hi", whole, 8000)
    if (reply.length < 32) throw new Lost()
    const key = Sealed.subkey(first, reply.slice(0, 16)), down = Sealed.subkey(key, Sealed.down)
    const open = Sealed.unseal(down, 0, reply.slice(16))   // Only a PC that knows the code's key can make this.
    if (!open) throw new Lost()
    const [head] = Sealed.unpack(open)
    number = 0
    line = { name: head.session, up: Sealed.subkey(key, Sealed.up), down, piece: head.piece }
    dress(head)
}

async function ask(head, load, patience = 60000) {
    const now = line, mine = ++number
    if (!now) throw new Lost()
    const mark = new Uint8Array(8)
    new DataView(mark.buffer).setUint32(0, mine, true)
    const sealed = Sealed.seal(now.up, mine, Sealed.pack(head), ...(load ? [load] : []))
    let reply
    try { reply = await post(now.name, new Blob([mark, sealed]), patience) } catch (e) { if (line === now) drop(); throw e }
    const open = Sealed.unseal(now.down, mine, reply)
    if (!open) { if (line === now) drop(); throw new Lost() }
    const [answer, body] = Sealed.unpack(open)
    if (answer.problem) throw Object.assign(new Problem(answer.problem), answer)
    return [answer, body]
}

function dress(head) {
    const color = /^#[0-9a-f]{6}$/i
    for (const [name, value] of Object.entries(head.colors || {})) if (color.test(value)) document.documentElement.style.setProperty("--" + name, value)
    $("pc").textContent = head.pc || ""
    if (head.pc) document.title = head.pc
    kept = !!head.kept
}

// ---- What's on the big pane ----
let landed = null   // { count, where } after a send
function show() {
    const state = !line ? "lost" : sending ? "sending" : "ready"
    document.body.dataset.state = line ? "ready" : "lost"
    $("lost").hidden = !!line
    $("flight").hidden = !line || !sending
    $("landed").hidden = !line || !!sending || !landed
    $("send").hidden = !line || !!sending || !!landed
    if (!line) $("send").hidden = true
}

let wake = null, tries = 0
const pause = ms => new Promise(done => { wake = done; setTimeout(done, ms) })
function drop() { line = null; show() }
addEventListener("visibilitychange", () => { if (!document.hidden && wake) wake() })
addEventListener("online", () => wake && wake())
addEventListener("pageshow", () => wake && wake())

async function stay() {
    if (!code || code.length !== 32) {
        document.body.classList.add("still")
        $("why").textContent = "Scan the code again"
        $("how").textContent = "This address is missing its key. The code on your PC has it."
        return show()
    }
    for (;;) {
        try {
            await hello()
            tries = 0
            show()
            if (sending) sending.go()
            await watch()
        } catch (e) {
            if (!(e instanceof Lost) && !(e instanceof Problem)) console.error(e)
            drop()
        }
        tries++
        $("why").textContent = tries < 3 ? "Finding your PC" : "Your PC isn’t answering"
        $("how").textContent = tries < 3 ? "" : sending ? "Open Phone on it again. Your photos go on from where they stopped."
            : kept ? "Open Phone on it, and this page comes back." : "Open Phone on it and scan the new code. Both need the same Wi-Fi."
        await pause(Math.min(500 * tries, 4000))
    }
}

let seen = -1
async function watch() {
    seen = -1
    for (;;) {
        const [news] = await ask({ do: "wait", seen }, null, 45000)
        seen = news.seen
        kept = news.kept
        offers(news.offers)
        tip()
    }
}

function tip() {
    const home = matchMedia("(display-mode: standalone)").matches || navigator.standalone
    $("tip").hidden = !kept || home
    // The icon carries the key, and an http page can't tell whose Wi-Fi it's on. SECURITY.md, "The page on another Wi-Fi".
    $("tip").textContent = (apple ? "Your PC remembers this phone. Tap Share, then Add to Home Screen, and next time you won’t need the code."
        : "Your PC remembers this phone. Open the menu, then Add to Home screen, and next time you won’t need the code.")
        + " Open or reload this page only on your own Wi-Fi, also from the icon or your history. On any other, a stranger could take this phone’s key to your PC."
}

// ---- Phone to PC ----
let sending = null
const things = (n, files) => {
    const images = files.every(f => f.type.startsWith("image/")), films = files.every(f => f.type.startsWith("video/"))
    const word = images ? "photo" : films ? "video" : "file"
    return n + " " + word + (n === 1 ? "" : "s")
}

class Flight {
    constructor(files) {
        this.rows = []
        this.running = 0
        this.failed = 0
        this.add(files)
    }
    add(files) {
        for (const file of files) this.rows.push({ id: hex(8), file, have: 0, told: false, done: false, busy: false })
        this.bytes = this.rows.reduce((n, r) => n + r.file.size, 0)
        this.strip()
    }
    strip() {
        const box = $("strip"), next = this.rows.filter(r => !r.done && !r.lost).slice(0, 4)
        for (const tile of [...box.children]) if (!next.some(r => r.id === tile.dataset.id) && !tile.classList.contains("gone")) {
            tile.classList.add("gone")
            setTimeout(() => { if (tile.dataset.url) URL.revokeObjectURL(tile.dataset.url); tile.remove() }, 360)
        }
        for (const row of next) if (![...box.children].some(t => t.dataset.id === row.id)) {
            const tile = document.createElement("span")
            tile.dataset.id = row.id
            // Decoding a 48-megapixel picture for a thumbnail costs more than sending it, so big ones get a sign.
            if (row.file.type.startsWith("image/") && row.file.size < 12e6) {
                tile.dataset.url = URL.createObjectURL(row.file)
                tile.style.backgroundImage = `url(${tile.dataset.url})`
            } else tile.append(sign(row.file.type))
            box.append(tile)
        }
    }
    paint() {
        const done = this.rows.filter(r => r.done).length, have = this.rows.reduce((n, r) => n + r.have, 0)
        $("count").textContent = this.rows.length === 1 ? "Sending " + things(1, [this.rows[0].file]) : `${done} of ${this.rows.length}`
        $("bar").firstChild.style.transform = `scaleX(${this.bytes ? have / this.bytes : 0})`
        const speed = this.since && have > this.from ? (have - this.from) / (performance.now() - this.since) * 1000 : 0
        const left = speed ? (this.bytes - have) / speed : 0
        $("note").textContent = left > 90 ? `About ${Math.round(left / 60)} minutes left. If your phone locks, this goes on when you unlock it.`
            : left > 20 ? "If your phone locks, this goes on when you unlock it." : this.rows.length === 1 ? "" : "Straight to your PC"
    }
    async go() {
        // Called again after every return of the PC. It knows how much of each file it has.
        const now = line, turn = this.turn = (this.turn || 0) + 1
        try {
            const open = this.rows.filter(r => !r.done && !r.lost)
            for (let at = 0; at < open.length; at += 500) {
                const some = open.slice(at, at + 500)
                const [answer] = await ask({ do: "send", files: some.map(r => ({ id: r.id, name: r.file.name, size: r.file.size, kind: r.file.type, when: r.file.lastModified })) })
                for (const row of some) { row.have = answer.have[row.id] || 0; row.busy = false; row.told = true }
            }
            this.since = performance.now()
            this.from = this.rows.reduce((n, r) => n + r.have, 0)
            show(); this.paint()
            await Promise.all([this.lane(now, turn), this.lane(now, turn), this.lane(now, turn)])
        } catch (e) {
            if (e instanceof Lost) return
            const missing = e.missing ? size(e.missing) : ""
            this.end()
            say(e.message === "full" ? `Your PC is ${missing} short on room.` : "Your PC couldn’t save that.")
            return
        }
        if (now === line && sending === this && turn === this.turn) this.finish()
    }
    async lane(now, turn) {
        const mine = () => now === line && turn === this.turn && sending === this
        for (let row; mine() && (row = this.rows.find(r => r.told && !r.done && !r.lost && !r.busy));) {
            row.busy = true
            do {
                let load
                try {
                    load = new Uint8Array(await row.file.slice(row.have, row.have + now.piece).arrayBuffer())
                } catch (e) { row.lost = true; this.failed++; break }   // iOS can throw a picked file away while the page sleeps.
                if (!mine()) return
                const [answer] = await ask({ do: "put", id: row.id, at: row.have }, load)
                if (!mine()) return   // The next round asks the PC how much it has.
                row.have = answer.have
                row.done = answer.done
                this.paint()
            } while (!row.done)
            this.strip()
        }
    }
    finish() {
        const done = this.rows.filter(r => r.done)
        this.end()
        if (this.failed) say(`${things(this.failed, this.rows.filter(r => r.lost).map(r => r.file))} didn’t make it. Pick ${this.failed === 1 ? "it" : "them"} again.`)
        if (!done.length) return show()
        landed = true
        $("total").textContent = done.length === 1 ? "It’s on your PC" : `All ${done.length} are on your PC`
        if (this.failed) $("total").textContent = things(done.length, done.map(r => r.file)) + " on your PC"
        $("where").textContent = "In Downloads, From phone"
        if (navigator.vibrate) navigator.vibrate(30)
        show()
    }
    end() {
        for (const tile of $("strip").children) if (tile.dataset.url) URL.revokeObjectURL(tile.dataset.url)
        $("strip").textContent = ""
        if (sending === this) sending = null
        show()
    }
}

function pick(input) {
    const files = [...input.files]
    input.value = ""
    if (!files.length) return
    landed = null
    if (sending) sending.add(files)
    else sending = new Flight(files)
    show(); sending.paint()
    if (line) sending.go()
}
for (const id of ["photos", "more", "files"]) $(id).addEventListener("change", e => pick(e.target))
for (const label of document.querySelectorAll("label[role=button]")) label.addEventListener("keydown", e => {
    if (e.key === "Enter" || e.key === " ") { e.preventDefault(); label.querySelector("input").click() }
})
$("stop").onclick = () => { const flight = sending; if (!flight) return; flight.end(); ask({ do: "stop" }).catch(() => {}); say("Stopped. What already landed stays.") }

$("write").onclick = () => { $("note-form").hidden = !$("note-form").hidden; if (!$("note-form").hidden) $("words").focus() }
$("never-mind").onclick = () => { $("note-form").hidden = true }
$("note-form").onsubmit = async e => {
    e.preventDefault()
    const text = $("words").value.trim()
    if (!text) return
    try {
        await ask({ do: "text", text })
        $("words").value = ""; $("words").blur(); $("note-form").hidden = true
        say("It’s on your PC")
    } catch (x) { say("That didn’t go through. Try again.") }
}

// ---- PC to phone ----
const got = new Map()   // id → { url, name, kind } for what's on this phone already
const size = n => n < 1e6 ? Math.max(1, Math.round(n / 1e3)) + " KB" : n < 1e9 ? (n / 1e6).toFixed(n < 1e7 ? 1 : 0) + " MB" : (n / 1e9).toFixed(1) + " GB"
function sign(type) {
    const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg"), use = document.createElementNS("http://www.w3.org/2000/svg", "use")
    const main = String(type).split("/")[0]
    use.setAttribute("href", "#i-" + ({ image: "image", video: "video", audio: "music", link: "link", text: "text" }[main] || "file"))
    svg.append(use)
    return svg
}
const web = text => /^https?:\/\/\S+$/i.test(text.trim())

function offers(rows) {
    const list = $("list")
    for (const item of [...list.children]) if (!rows.some(o => o.id === item.dataset.id)) item.remove()
    for (const o of rows) if (![...list.children].some(i => i.dataset.id === o.id)) list.prepend(card(o))
    $("offers").hidden = !rows.length
}

// A long name breaks after a _ or a -, and gives up its middle first: the start and the ending tell files apart.
function short(name) { const all = [...name]; return all.length > 64 ? all.slice(0, 44).join("") + "…" + all.slice(-18).join("") : name }
function named(title, name) { title.replaceChildren(...name.split(/([^_-]*[_-]+)/).filter(Boolean).flatMap(part => [part, document.createElement("wbr")])) }

function card(o) {
    const item = document.createElement("li"), name = document.createElement("div"), title = document.createElement("b"), under = document.createElement("small")
    item.dataset.id = o.id
    name.className = "name"
    name.append(title, under)
    if (o.text !== undefined) {
        const link = web(o.text)
        item.className = "words"
        title.textContent = link && o.name && !o.text.startsWith(o.name) ? o.name : o.text
        const act = document.createElement(link ? "a" : "button")
        act.className = "get"
        act.textContent = link ? "Open" : "Copy"
        if (link) { act.href = o.text.trim(); act.target = "_blank"; act.rel = "noopener noreferrer" }
        else act.onclick = () => copy(o.text)
        item.append(sign(link ? "link" : "text"), name, act)
        return item
    }
    named(title, short(o.name))
    if (short(o.name) !== o.name) title.onclick = () => named(title, o.name)   // A tap shows all of it.
    under.textContent = size(o.size)
    const act = document.createElement("button")
    act.className = "get"
    act.textContent = "Get"
    act.onclick = () => fetchOffer(o, item, act, under, true)
    item.append(sign(o.kind), name, act)
    // A picture shows itself. Holding it is the way into Photos, and it has to be here for that.
    if (/^image\/(jpeg|png|gif|heic|avif|webp)$/.test(o.kind) && o.size < 40e6) fetchOffer(o, item, act, under, false)
    return item
}

async function fetchOffer(o, item, act, under, asked) {
    if (got.has(o.id)) return open(o, item)
    if (act.disabled) return
    act.disabled = true
    const parts = []
    let have = 0
    while (have < o.size) {
        try {
            const [, body] = await ask({ do: "get", id: o.id, at: have })
            if (!body.length) throw new Problem("odd")
            parts.push(body); have += body.length
            under.textContent = have < o.size ? `${Math.floor(have / o.size * 100)}% of ${size(o.size)}` : size(o.size)
        } catch (e) {
            if (e instanceof Lost && item.isConnected) { await pause(1500); continue }
            act.disabled = false
            under.textContent = "It’s no longer on offer"
            return
        }
    }
    const file = new Blob(parts, { type: /^(image|video|audio)\//.test(o.kind) || o.kind === "application/pdf" ? o.kind : "application/octet-stream" })
    got.set(o.id, { url: URL.createObjectURL(file) })
    act.disabled = false
    if (o.kind.startsWith("image/")) {
        const thumb = new Image()
        thumb.alt = ""
        thumb.src = got.get(o.id).url
        item.querySelector("svg").replaceWith(thumb)
        act.textContent = apple ? "View" : "Save"
        thumb.onclick = () => look(o)
        if (asked) open(o, item)
        return
    }
    // Safari only saves on a tap of its own, so the button becomes the real link.
    const link = document.createElement("a")
    link.className = "get"; link.textContent = "Save"; link.href = got.get(o.id).url; link.download = o.name
    act.replaceWith(link)
    if (apple) under.textContent = size(o.size) + ". Goes to Files, in Downloads"
    else if (asked) link.click()
}
function open(o) { if (apple && o.kind.startsWith("image/")) look(o); else save(o) }
function save(o) { const a = document.createElement("a"); a.href = got.get(o.id).url; a.download = o.name; a.click() }
function look(o) {
    $("picture").src = got.get(o.id).url
    $("hold").textContent = apple ? "Hold the picture, then Save to Photos" : ""
    $("viewer").showModal()
}
$("shut").onclick = () => $("viewer").close()

function copy(text) {
    // The clipboard's own interface is for https pages only. This older way works in both browsers.
    const box = document.createElement("textarea")
    box.value = text; box.style.cssText = "position:fixed;top:0;opacity:0"
    document.body.append(box); box.select(); box.setSelectionRange(0, text.length)
    say(document.execCommand("copy") ? "Copied" : "Hold the text to copy it")
    box.remove()
}

let quiet
function say(text) { $("toast").textContent = text; $("toast").classList.add("up"); clearTimeout(quiet); quiet = setTimeout(() => $("toast").classList.remove("up"), 4200) }

show()
stay()
