.pragma library

// The compositor behind a stage's own program (../GuestHost.qml). It outlives the page: Qt crashes when a compositor goes
// away while the last frame of a program is still on its way out.
var host = null
// A page can't write to a library's variable itself.
function keep(made) { host = made }
