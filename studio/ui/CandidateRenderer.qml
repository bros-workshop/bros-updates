import QtQuick

// Coalesce draft changes while allowing a completed frame from the same control to paint.
Item {
    id: renderer
    required property var studio
    required property var option
    required property var candidate
    property bool requested: false
    // A result can be highlighted in Search before its page is opened.
    property var pageId: studio.page.id
    readonly property string subject: JSON.stringify([pageId, option.key])
    readonly property string request: requested && option.can_render_candidate && candidate !== undefined
        ? JSON.stringify([pageId, option.key, candidate]) : ""
    property string image: ""
    property string error: ""
    property string submitted: ""
    property bool busy: false
    property int generation: 0
    onSubjectChanged: {
        generation++;
        image = "";
        error = "";
        submitted = "";
    }
    onRequestChanged: {
        if (!request) {
            generation++;
            submitted = "";
            image = "";
            error = "";
        } else if (!wake.running) {
            wake.start();
        }
    }
    function dispatch() {
        if (busy || !request || submitted === request) return;
        const self = renderer, pending = request, epoch = generation, args = JSON.parse(pending);
        submitted = pending;
        busy = true;
        studio.run(["candidate", args[0], args[1], JSON.stringify(args[2])], r => {
            if (!self) return;  // the page has moved on
            busy = false;
            if (epoch === generation && request) {
                if (r.ok) {
                    image = studio.localUrl(r.image);
                    error = "";
                } else if (pending === request) {
                    error = r.error || "Candidate preview unavailable";
                    image = "";
                }
            }
            if (request !== submitted && !wake.running) wake.start();
        });
    }
    Timer { id: wake; interval: 40; onTriggered: renderer.dispatch() }
}
