.pragma library

const labels = {
    "hardware.queue.test": "Print a test page",
    "hardware.queue.pause": "Pause queue",
    "hardware.queue.resume": "Resume queue",
    "hardware.job.hold": "Hold",
    "hardware.job.release": "Release",
    "hardware.job.cancel": "Don’t print it",
    "hardware.printer.find": "Find printers",
    "hardware.printer.check": "Check printer",
    "hardware.printer.check_address": "Try its local address",
    "hardware.printer.add": "Set up printer"
}

function action(choice, job) {
    if (choice?.op === "hardware.job.release" && job?.interrupted) return "Print it again"
    return labels[choice?.op] || ""
}

function question(choice, job) {
    const name = job?.title || "this document"
    switch (choice.op) {
    case "hardware.job.release": return job?.interrupted ? "Print " + name + " again?" : "Release " + name + "?"
    case "hardware.job.cancel": return "Stop printing " + name + "?"
    case "hardware.job.hold": return "Hold " + name + "?"
    case "hardware.printer.add": return "Set up " + choice.subject + "?"
    default: return action(choice) + "?"
    }
}

function uncertain(result, device, job) {
    const attempted = result?.status === "unverified" ? result.attempted : null
    return !!attempted && attempted.device === device && (!attempted.job || attempted.job === job)
}

function jobStatus(job) {
    if (job.interrupted) return "Stopped partway"
    if (job.state === "Held") return "On hold"
    return job.state
}

function connection(info) {
    return info.encrypted ? "Encrypted connection" : "Local connection"
}

function consequence(review, job) {
    const e = review.effect
    switch (review.choice.op) {
    case "hardware.queue.pause":
        return e.shared === false ? "This pauses every job in this queue until you choose Resume queue."
                                  : "This pauses the whole queue for everyone who uses this printer."
    case "hardware.queue.resume":
        return "Printing will continue for everyone waiting here. Jobs on hold stay on hold."
    case "hardware.queue.test":
        return "The printer will use one sheet of paper."
    case "hardware.job.hold":
        return "Only this document will wait until you choose Release."
    case "hardware.job.release":
        if (job?.interrupted) return "It stopped partway, so some pages may already be in the tray. This prints it from the start."
        return e.may_start_printing ? "Only this document will be released. It can start printing right away." : "Only this document will be released. It’ll print when the queue resumes."
    case "hardware.job.cancel":
        return "You’ll need the original document to print it later."
    case "hardware.printer.find":
        return "Search this network once. You can check a printer before you set it up."
    case "hardware.printer.check":
    case "hardware.printer.check_address":
        return "Ask this printer what it supports. Nothing will print."
    case "hardware.printer.add":
        return e.changes_default ? "This will be your default printer." : "You’ll be able to choose it when you print."
    }
    return ""
}

function notice(result) {
    if (!result) return ""
    switch (result.status) {
    case "changed": return "Something changed. Check the printer and choose again."
    case "expired": return "That choice expired. Check the printer and choose again."
    case "denied": return "You don’t have permission to do that. Check your printer access."
    case "sign_in_canceled": return "Sign-in canceled. Choose again to sign in."
    case "unavailable": return "The printer didn’t answer. Check its connection and try again."
    case "closed": return "Reopen Hardware on your unlocked desktop to check printing."
    case "unverified": return "Check the printer before trying again. It may have already started."
    case "unsupported": return "That choice is no longer available. Refresh to see what you can do."
    case "verified":
        if (result.proof === "scheduler_state" && result.attempted?.job && result.job !== result.attempted.job)
            return "Check the printer before trying again."
        switch (result.attempted?.op) {
        case "hardware.queue.pause": return "Queue paused."
        case "hardware.queue.resume": return "Queue resumed."
        case "hardware.job.hold": return "Your document is on hold."
        case "hardware.job.cancel": return "Printing canceled."
        case "hardware.job.release": return ""
        case "hardware.queue.test": return "Test page sent. Confirm when it comes out."
        case "hardware.printer.add": return "You’re ready to print."
        }
    }
    return ""
}
