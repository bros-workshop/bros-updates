.pragma library

// The bar's clock for a moment, from the tokens of core/lib/clock_form.py. The bar's own reading of them is
// topshelf/plugin/lib/clocktext.luau. The moment is a Date whose UTC fields read as the wall clock.
function write(token, at) {
    if (token[0] === "'") return token.slice(1)
    const names = token.split("|"), two = n => String(n).padStart(2,"0")
    if (names.length > 1) {
        const day = at.getUTCDate()
        return {a:() => names[1+at.getUTCDay()], b:() => names[1+at.getUTCMonth()], p:() => names[at.getUTCHours() < 12 ? 1 : 2],
                o:() => day+names[1+(day%10 < 4 && Math.floor(day/10) !== 1 ? day%10 : 0)]}[names[0]]()
    }
    const hour = at.getUTCHours()
    const value = {d:two(at.getUTCDate()), m:two(at.getUTCMonth()+1), y:two(at.getUTCFullYear()%100), Y:String(at.getUTCFullYear()),
                   H:two(hour), I:two(hour%12 || 12), M:two(at.getUTCMinutes()), S:two(at.getUTCSeconds()), V:two(week(at))}[token.slice(-1)]
    return value === undefined ? "" : token[0] === "-" ? value.replace(/^0(?=.)/,"") : value
}

// The week of the year, as calendars number them: the first one has the year's first Thursday.
function week(at) {
    const day = new Date(Date.UTC(at.getUTCFullYear(),at.getUTCMonth(),at.getUTCDate()))
    day.setUTCDate(day.getUTCDate()+4-(day.getUTCDay() || 7))
    return Math.ceil(((day-Date.UTC(day.getUTCFullYear(),0,1))/86400000+1)/7)
}
