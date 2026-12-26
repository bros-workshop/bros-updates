.pragma library
// Every word of the April prank, from its script, unchanged. A year's running order is in years.json.

const truth = {buy: "Free, actually.", yes: "Did nothing.", cancel: "Nothing to cancel."}
const partings = ["No answer. We’ll take that as a maybe.", "We’ll ask again at a worse time.", "Left on read. By our own customer."]
const lateParting = "Fine. We’ll ask your emergency contact."
const pill = "make it stop · Esc"

const license = {
    title: "Your BrOS license has expired", later: "It’s later.",
    body: "Enter your new license key below, or later in Settings.",
    key: "THISBROSWILLSTAYFREE",
    activate: "Activate", remind: "Remind me later", never: "Remind me never",
    tiny: "License type: Home, Single Desktop. Expired April 1.",
    empty: "That’s an empty key. We checked it anyway. It’s also expired.",
    partial: "Invalid key. But we like where it’s going.",
    accepted: "Key accepted.",
    ignored: "Take your time. It isn’t getting any less expired."
}
const corner = [[0, "BrOS Evaluation Copy · Unlicensed"], [25, "Unlicensed. We’re not mad."], [50, "We’re a little mad."]]
const banner = {
    label: "ADVERTISEMENT", body: "Tired of banner ads? Remove this banner for only $4.99 a month.", button: "Remove banner",
    tiny: "Banner-free plan includes up to 2 banners.",
    second: "Tired of TWO banner ads? Remove both for only $8.99 a month."
}
const cookie = {
    title: "We value your privacy",
    body: n => "BrOS and our " + n + " trusted partners use cookies to remember you, recognize you, and recognize you again from further away.",
    accept: "Accept all", reject: "Reject all, one at a time", link: "Privacy Policy",
    tiny: "We have not met most of our partners. We trust them anyway.",
    parting: "No answer. Our partners voted, and you accept."
}

// The cards that are only words, boxes and buttons. buttons: [label, what kind of answer it is].
const cards = {
    account: {
        title: "Link your BrOS Account",
        body: "Your wallpaper, your clock and your left mouse button now sync to the cloud. An account is required to keep clicking.",
        strip: ["NEW", "Skip the password. Mail us your face, your voice and a sample of your walk, and sign in hands-free in 6 to 8 weeks."],
        buttons: [["Create account", "yes"], ["Continue as a guest on my own computer", "no"]],
        link: ["Terms of Service", 0],
        tiny: "Accounts are free for the first 14 clicks. Faces cannot be returned.",
        parting: "We made one for you. Your username is User3. The first two were taken."
    },
    extras: {
        title: "Before you continue: recommended extras",
        boxes: ["BroBar search toolbar", "Make BroBar my home page", "Make BroBar my wallpaper", "Make BroBar my emergency contact"],
        stubborn: [0, 1, 2, 3], more: ["Make BroBar my middle name", "Name my firstborn BroBar"], every: 3,
        buttons: [["Install all", "yes"], ["Install all (recommended)", "yes"]],
        tiny: "Unchecking a box checks it again for your convenience.",
        parting: "Timed out. BroBar is very hurt."
    },
    "share-everything": {
        title: "Help us improve BrOS",
        body: "Share a little anonymous data to make BrOS better for everyone:",
        boxes: ["Crash reports", "Screen size", "Favorite window", "Hopes", "Dreams", "The thing you were about to type", "Bulge imprint*"],
        stubborn: [6], again: ["Bulge imprint (required)", "Bulge imprint (we insist)", "Bulge imprint (it’s for science)"],
        more: ["Shoe size", "Favorite cousin", "What you had for lunch", "A second, backup bulge imprint"], every: 2,
        buttons: [["Share everything", "yes"], ["Ask me again every day", "no"]],
        link: ["*Required by law. See our Bulge Imprint Compliance Notice.", 12],
        tiny: "“Anonymous” means we won’t tell you who we told.",
        parting: "No answer. We’ll estimate the imprint."
    },
    clock: {
        titles: ["It’s currently a weekday, probably", "It’s currently now"],
        body: "The exact time is now a Premium feature. Free users get the general vibe.",
        buttons: [["Tell me the time: $0.49", "buy"], ["I’ll look out a window", "no"]],
        tiny: "Minutes sold separately. Seconds are not available in your region.", stays: true
    },
    "ai-trash": {
        title: "AI is now in your Trash", sparkle: true,
        body: "It’s also in your clock, your scroll bars and this sentence. You can’t turn it off, but you can rename it.",
        boxed: "AI summary: This is a pop-up about AI.",
        buttons: [["Ask my Trash a question", "ask"], ["Let my trash be trash", "no"]],
        answers: ["Your Trash says it’s “on a journey.”", "Your Trash says, “Great question!” and nothing else.", "Your Trash would like to circle back."],
        tiny: "AI may be wrong about what is in your Trash.",
        added: "AI is now in this pop-up.", badge: "now with AI",
        parting: "Closing. The AI in this pop-up thought it was best."
    },
    broguard: {
        title: "BroGuard Anti-Cheat",
        body: "Suspicious activity detected: you closed that pop-up faster than our testers believed possible.",
        buttons: [["Appeal: $4.99", "buy"], ["I’m just good at this", "no"]],
        tiny: "Skill is a violation of Section 9."
    }
}
const quick = {
    diagonals: ["Diagonal pointer movement is a Premium feature.", "I’ll go around"],
    "smaller-pop-up": ["This pop-up is sponsored by a smaller pop-up.", "Close the big one"],
    clicks: ["You have 12 clicks left this month.", "OK (uses 1 click)"],
    blocker: ["Good news: your pop-up blocker is working.", "Thanks, pop-up"],
    basic: ["Congratulations! You’ve been upgraded to Basic.", "Wow, Basic"],
    thanks: ["Thank you for your purchase of 1 pop-up. This is it.", "Worth it"]
}
const smaller = "This pop-up is sponsored by an even smaller pop-up."
function vibe(hour) { return "It’s currently " + (hour < 5 ? "late" : hour < 12 ? "morning" : hour < 17 ? "afternoon" : hour < 22 ? "evening" : "late") + "-ish" }

const bigbro = {
    title: "Big Bro Premium", label: "Suggested question", question: "What time is it?", ask: "Ask", status: "Thinking at Free speed",
    first: ["It’s", " a Premium question."], second: "Premium Big Bro says that faster.",
    body: "Free Big Bro can read the question. Premium Big Bro can care.",
    buttons: [["Make him care: $6.99/mo", "buy"], ["Keep the Big Bro who shrugs", "no"]],
    tiny: "Premium answers may be identical."
}
const crate = {
    shout: "YOU FOUND A BRO CRATE!!", badges: ["DAILY GIFT", "1 FREE OPEN", "99% OFF", "LIMITED", "LIMITED (AGAIN)"],
    ends: n => "OFFER ENDS IN 0:0" + n, extended: "EXTENDED!", pity: n => "LEGENDARY guaranteed in " + n + (n === 1 ? " crate" : " crates"),
    wallet: n => String(n).replace(/(\d)(\d{3})$/, "$1,$2") + " BroBucks", gift: "(welcome gift!)", bonus: "+5 BroBucks!",
    price: "Crates cost 1,200 BroBucks. BroBucks come in packs of 1,150.",
    ticker: "1 BroGem = 7.3 BroBucks · BroGems come in packs of 9 · 9 BroGems = $4.99 · BroGems cannot be spent on crates",
    open: "OPEN FREE CRATE!!", another: "OPEN ANOTHER: 1,200 BroBucks", spot: "You’re only 45 BroBucks short! We’ll spot you.",
    decline: "no thanks, I hate treasure", odds: "Odds", tiny: "Contains simulated gambling, crude humor and one (1) pixel.",
    auto: "AUTO-OPEN: ON", reel: ["COMMON", "UNCOMMON", "RARE", "EPIC", "LEGENDARY"],
    prizes: [["SO CLOSE!!", "COMMON", "One (1) Pixel", "“Gray. Lightly used.”"],
             ["SO CLOSE!! AGAIN!!", "RARE", "One (1) Pixel", "“Also gray. But rare.”"],
             ["LEGENDARY!!!", "LEGENDARY", "A Button That Works", "“Ends all of this. Really.”"]]
}
const littlebro = {
    front: "YOUR AD HERE", back: "AND HERE", first: "I’m sponsored now.", second: "They gave me a lanyard.",
    there: "That one works.", brought: "This one works.", after: "Keeping the lanyard."
}
const cancel = {
    title: "Canceling is easy", body: "Just say it in plain words, like everything else in BrOS.",
    tiny: "Flags are case-sensitive and change weekly.", tutorial: "Watch this short tutorial.", button: "Cancel Premium Plus",
    rounds: [["", "bro cancel my subscription", ["error: plain words are a Premium feature", "try: bro subscription --cancel"]],
             ["", "bro subscription --cancel", ["error: missing --confirm"]],
             ["bro subscription --cancel", " --confirm", ["error: --confirm needs --no-really"]],
             ["bro subscription --cancel --confirm", " --no-really", ["are you sure? add --are-you-sure=yes"]],
             ["bro subscription --cancel --confirm --no-really", " --are-you-sure=yes", ["error: this week, yes means no. add --yes-means=no"]],
             ["bro subscription --cancel --confirm --no-really --are-you-sure=yes", " --yes-means=no", ["Canceled.", "To celebrate, you've been upgraded to Premium Plus."]]]
}
const rgb = {
    title: "Your RGB is now RG",
    body: "<font color='#8d8d8d'>Blue</font> has moved to its own plan. The price follows demand, and demand is rising while you read this.",
    price: cents => "Blue: $" + (cents / 100).toFixed(2) + " a month",
    pay: "Pay before it goes up", haggle: "Haggle", tiny: "Teal, purple and most skies also require blue.",
    offers: ["$2.50. And we throw in teal.", "$1.00. Teal, and most of purple.", "A quarter. We have smaller pop-ups to feed.", "Fine. Free. It was always free."],
    deal: "Pleasure doing business", lines: ["It was cheaper when you got here.", "Blue is now a luxury good."]
}
const plans = {
    title: "You’ve reached your pop-up limit",
    body: n => "Your plan includes " + n + " pop-ups a month, and you’ve now seen all " + n + ". Choose a plan to keep being interrupted.",
    heads: [["Free", "What you have now", "$0", "forever"], ["Premium", "What we’d like you to have", "$9.99 a month", "SAVE −100%!"],
            ["Ultra", "Please don’t look at this one", "$9.98 a month", "billed whenever"]],
    was: "$4.99", ribbon: "BEST VALUE!", sticker: "MOST\nPOPULAR*",
    rows: [["Every Deck and effect", "✓", "3 kickflips a month", "4 kickflips a month"], ["Works with no internet", "✓", "–", "–"],
           ["Banner ads", "–", "✓", "✓ Two at once"], ["Pop-ups", "–", "✓ Unlimited", "✓ Unlimited, and louder"],
           ["An account", "–", "✓", "✓ Two accounts"], ["Trusted partners", "0", "✓ 1,482", "✓ All of them"],
           ["The exact time", "✓", "Afternoon-ish", "✓ Minutes included"], ["The color blue", "✓", "Add-on", "Add-on"],
           ["Big Bro cares", "Always did", "✓", "✓ Too much"], ["AI in your Trash", "–", "✓", "✓ And in your shoes"],
           ["Daily Bro Crate", "–", "✓", "✓ Opens itself"], ["Bulge imprint on file", "–", "✓", "✓ Framed"],
           ["A lanyard", "–", "✓", "✓ Gold"], ["Your firstborn", "You keep", "We keep", "Shared custody"], ["Peace and quiet", "✓", "–", "–"]],
    decline: "No thanks, I’ll go without", warning: "Warning: on Free, your desktop may become quiet, private and entirely yours.",
    premium: "Get Premium", ultra: "Get Ultra", sold: "Sold out", footnote: "*Chosen by 0 of 3 users.",
    tiny: "Prices shown before taxes, fees, surcharges, the fee for showing you the fees, and blue."
}
const reveal = {
    title: "April Fools!", body: "All a joke. BrOS is still free, still private and still yours, and nothing changed.",
    buttons: ["You got me", "I knew the whole time", "I won’t warn the others"]
}
const terms = {
    title: "BrOS Terms of Service, Privacy Policy and Biometric Notice", version: "Version 41,000 · Last updated while you were reading this line",
    first: "PLEASE READ ALL OF THIS CAREFULLY. YOU HAVE ALREADY AGREED TO IT.", last: "Scrolling to the bottom means you accept. So does not scrolling.",
    buttons: ["I agree", "I agree, but with a sigh"],
    sections: [
        ["Acceptance", "You accepted these Terms by turning your computer on, by leaving it off, or by being described to us by someone who did."],
        ["Definitions", "“You” means you. “We” means us, our 1,482 trusted partners, and anyone we have met. “Yours” is a word we are phasing out."],
        ["Your License", "We grant you a limited, revocable, mildly resentful license to look at your own desktop. The left half is licensed separately."],
        ["Your Stuff", "Anything you type, draw, hum or think near the computer belongs to us forever, throughout the universe, in every medium now known or later regretted. This includes your wallpaper, your high scores and your good ideas. Your bad ideas remain yours."],
        ["Payment", "Prices may change at any time, including during checkout and afterward. All sales are final. All refunds are also sales."],
        ["BroBucks", "BroBucks have no cash value. For the purposes of this agreement, neither do you."],
        ["Crates", "Crate odds are published as required by law. The odds are: yes."],
        ["Privacy", "We take your privacy seriously. We take it, and we keep it somewhere safe from you."],
        ["What We Collect", "Everything. For a complete list, see “everything.”"],
        ["Who We Share It With", "Our trusted partners, their trusted partners, and one guy who asked nicely."],
        ["Biometrics", "Your computer can’t see, hear or measure you, so you agree to send us the following by mail: your face, your voice, a sample of your walk, and your bulge imprint."],
        ["Bulge Imprint Compliance Notice", "This notice is required by law. We know, because we required it.\n(a) Imprints must be submitted in modeling clay, at your own expense.\n(b) We use your imprint to confirm your identity, personalize your ads and settle an argument at the office.\n(c) Imprints are stored securely, on a shelf.\n(d) You may ask us to delete your imprint at any time. We keep the mold."],
        ["Cancellation", "You may cancel at any time using the cancellation command. The cancellation command changes weekly. For this week’s command, see Section 14."],
        ["This Week’s Command", "See Section 13."],
        ["Big Bro", "Big Bro Free knows the answer to your question. Whether he shares it is a billing matter."],
        ["Little Bro", "Little Bro is an independent contractor. His opinions are his own. The lanyard is ours."],
        ["Time", "You agree that it is currently afternoon-ish, regardless of the time."],
        ["Your Emergency Contact", "Your emergency contact is BroBar. In an emergency, BroBar will be shown an ad."],
        ["Disputes", "All disputes are settled by binding arbitration. The arbitrator is us, in a different hat."],
        ["Liability", "We are not liable for anything, ever, including this sentence. You are liable for everything, including us."],
        ["Changes", "We may change these Terms at any time without telling you. We changed them twice during this sentence."],
        ["Your Soul", "We make no claim on your soul. We ran the numbers and the firstborn tested better."],
        ["Your Firstborn", "You grant us your firstborn child. If you have no firstborn, you agree to get one within a reasonable time. A second-born of equal or greater value may be substituted at our discretion. We may return the child at any time, for any reason. You pay the shipping."],
        ["Severability", "If any part of these Terms is found unenforceable, we will enforce that part harder."],
        ["Reading These Terms", "If you have read this far, you have read more of these Terms than we have. You are now our legal department. The position is unpaid, permanent and hereditary. See Section 23."],
        ["Entire Agreement", "This is the entire agreement, except for the parts we haven’t shown you."]
    ]
}
