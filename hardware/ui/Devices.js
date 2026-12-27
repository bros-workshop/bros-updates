.pragma library

// Inventory kinds and destinations are closed sets. Device text is never
// interpreted as a command, a file name, markup or a navigation target.
const labels = {
    keyboard: "Keyboard", mouse: "Mouse", touchpad: "Touchpad", stylus: "Stylus",
    touchscreen: "Touchscreen", controller: "Controller", display: "Display", dock: "Dock",
    printer: "Printing", "video capture": "Video capture", "video device": "Video device",
    wifi: "Wi-Fi", ethernet: "Ethernet", bluetooth: "Bluetooth", accessory: "Bluetooth device",
    input: "Audio input", output: "Audio output", audio: "Audio", drive: "Removable drive",
    graphics: "Graphics", processor: "Processor", memory: "Memory", battery: "Battery",
    power: "Power adapter"
}

function title(kind) {
    return labels[kind] || "Device"
}

function filterFor(page) {
    const name = page.toLowerCase().replace(/[- _]/g, "")
    const key = ({mixer: "audio", displays: "display", printers: "printer",
                  headphones: "output", microphone: "input", mic: "input"})[name] || name
    return Object.keys(labels).includes(key) ? key : ""
}

function belongs(d, group) {
    return !group || d.kind === group || (group === "audio" && ["input", "output"].includes(d.kind))
}

// The desktop, never an individual USB endpoint, owns these controls.
function links(d) {
    if (!d) return []
    if (d.destination === "dock" && d.attached === true)
        return [{page: "desk", title: "Remember this setup"}]
    if (d.kind === "keyboard")
        return [{page: "caps", title: "Caps Lock"}, {page: "shortcuts", title: "Keyboard shortcuts"}]
    if (d.kind === "mouse" || d.kind === "touchpad")
        return [d.kind === "mouse" ? {page: "fit", title: "Mouse buttons"} : {page: "kickflip", title: "Workspace swipe"},
                {page: "cursor", title: "Cursor"}, {page: "mouse", title: "Mouse effects"}]
    if (d.kind === "processor" || d.kind === "graphics") return [{page: "lift", title: "What effects cost"}]
    if (d.destination === "displays")
        return [{page: "displays", title: "Arrange displays"},
                {page: "afterglow", title: "Screen warmth"},
                ...(d.facts?.includes("DisplayLink") ? [{page: "appearance", title: "DisplayLink cursor"}] : [])]
    if (d.destination === "mixer") return [{page: "mixer", title: "Open Mixer"}]
    if (d.destination === "files") return [{page: "files", title: "Open in Files"}, {page: "eject", title: "Eject"}]
    if (d.destination === "wifi") return [{page: "wifi", title: "Choose a network"}]
    if (d.destination === "bluetooth") return [{page: "bluetooth", title: "Bluetooth controls"}]
    return []
}

// Only presentation changes. Keep the complete local ID on every review
// and keep the opaque handle for selection, including same-model queues.
function displayName(d) {
    if (!d) return ""
    if (d.kind !== "printer") return d.name
    const match = /^([A-Za-z0-9-]{1,44})-[0-9a-f]{8}$/.exec(d.name)
    return match ? match[1].replace(/-/g, " ") : d.name
}

function caption(d) {
    if (d.kind === "printer") return "View printing"
    return links(d).length ? "Details and controls" : "Details"
}

function held(d) {
    return d.queue?.jobs.filter(job => job.state === "Held").length || 0
}

// Navigation slots are never inventory rows. Preserve individual adapters
// in the filtered list when there is more than one of the same kind.
function connections(devices) {
    return ["bluetooth", "ethernet", "wifi"].map(kind => {
        const rows = devices.filter(d => d.kind === kind)
        if (rows.length === 1) return rows[0]
        return {kind: kind, name: title(kind), facts: [],
                state: rows.length ? rows.length + " adapters" :
                       kind === "ethernet" ? "No adapter reported" : "Open controls"}
    })
}

function hue(d) {
    if (d.attached === false) return "#a1afc5"
    if (d.attention || held(d)) return "#ffbf6a"
    if (d.recent) return "#61ecea"
    if (["input", "output", "accessory", "bluetooth", "display"].includes(d.kind)) return "#c1a1ff"
    if (["power", "battery", "printer", "wifi"].includes(d.kind)) return "#7ceeca"
    if (["keyboard", "mouse", "stylus", "touchpad"].includes(d.kind)) return "#61ecea"
    return "#80caff"
}

function tag(d) {
    const label = title(d.kind)
    if (d.attention) return "NEEDS ATTENTION"
    if (d.recent) return "JUST CONNECTED"
    if (held(d)) return "PRINT QUEUE"
    return ((d.built_in ? "Built-in " : "") + label).toUpperCase()
}

function status(d) {
    // Put information that changes a decision on the card, even before opening Details.
    let parts = [d.state]
    if ((d.attention || d.recent) && d.name !== title(d.kind)) parts.unshift(title(d.kind))
    if (d.kind === "printer" || d.kind === "input" || d.kind === "output" || d.kind === "battery")
        parts = parts.concat(d.facts)
    if (d.kind === "printer" && displayName(d) !== d.name) parts.unshift("ID " + d.name.slice(-8))
    if (held(d)) parts.push(held(d) + " on hold")
    if (d.matches > 1) parts.push(d.matches + " with this name")
    return parts.join(" · ")
}

function connection(d) {
    if (d.kind === "wifi" && d.active && d.facts.length > 1)
        return d.state + " · " + d.facts.slice(1).join(" · ")
    if (d.kind === "ethernet" && d.facts.length > 1)
        return d.state + " · " + d.facts[1]
    return d.state
}

function note(d) {
    if (!d.destination && ["display", "output", "accessory", "wifi", "bluetooth"].includes(d.kind)) return ""
    switch (d.kind) {
    case "dock": return d.attached === false
        ? "Reconnect this dock and refresh to check its displays, sound and network adapters."
        : "Pick the workspaces and speakers to bring back when these screens reconnect."
    case "keyboard": return "Caps Lock and keyboard shortcuts apply across keyboards."
    case "mouse": case "touchpad": return "These controls change the desktop pointer. Individual button mapping is unavailable here."
    case "display": return "Screen warmth changes the color of the desktop."
    case "input": return "Mixer reports the input route and level. This view never records audio."
    case "output": return "Open Mixer to choose an output or change the volume for each app."
    case "bluetooth": return "Open Bluetooth controls to pair or reconnect a device."
    case "accessory": return "Bluetooth controls show your paired devices and connection options."
    case "wifi": return "Open Wi-Fi to choose a network or manage saved connections."
    case "ethernet":
        if (d.state === "No link") return "Check the cable at both ends, then refresh."
        if (d.attention) return "There’s a physical link, but no active network. Check the router or network settings, then refresh."
        if (d.active) return "The wired network is connected. Internet access hasn’t been tested."
        return "Refresh to check the wired link again."
    case "video capture": case "video device": return "The driver reported this device. This view never opens the camera."
    case "drive": return "Eject it before you unplug it."
    case "printer": return "This printer is set up. Its connection hasn’t been checked."
    }
    return ""
}

function empty(group, snapshot) {
    switch (group) {
    case "printer": return snapshot?.scheduler ? "No printer yet" : "Printer setup is unavailable here."
    case "dock": return "Dock identification is unavailable here."
    case "bluetooth": return snapshot?.bluetooth ? "No Bluetooth radio was reported." : "Bluetooth status is unavailable."
    case "wifi": return "No Wi-Fi adapter was reported."
    case "ethernet": return "No Ethernet adapter was reported."
    case "audio": return snapshot?.mixer ? "Mixer reported no audio devices." : "Mixer is unavailable."
    case "display": return snapshot?.system ? "No displays were reported." : "Display information is unavailable."
    case "": return snapshot?.guarded ? "Live device access is off" : "No devices reported yet"
    default: return "No " + title(group).toLowerCase() + " was reported."
    }
}

function guidance(group, snapshot) {
    if (!group && snapshot?.guarded) return "This session only lists test devices. You can still open connection controls."
    if (!group) return "Connect a device and refresh, or use the controls below."
    if (group === "ethernet") return "Connect a wired adapter or dock and refresh to check the link."
    if (group === "dock") return "Check Devices for attached displays, audio and network adapters."
    if (group === "printer" && !snapshot?.scheduler) return "No search has started. Refresh when printing is available."
    if (group === "printer") {
        const find = snapshot?.printing?.choices.some(c => c.op === "hardware.printer.find")
        return find ? "Choose Find printer to search this network once." : "Driverless setup is unavailable in this session."
    }
    if (["input", "audio"].includes(group) && !snapshot?.mixer) return "Refresh when Mixer is available."
    return "Check the connection and refresh."
}
