import QtQuick
import Quickshell.Io
import ".."

// Present this item on a transparent surface covering exactly the selected
// output. Halfpipe fits the desktop and this surface together during a trial.
FocusScope {
    id: page
    required property string rootPath
    required property string port
    property string layoutToken: ""
    signal finished(bool kept, string notice)
    property var target: null
    property var original: null
    property var wanted: null
    property string token: ""
    property string waiting: "open"
    property string notice: ""
    property bool weak: false
    property bool saved: false
    property bool closed: false
    property bool live: false
    property bool raw: false
    property double deadline: 0
    property int seconds: 0
    readonly property bool idle: !closed && !waiting && !live && !!target
    readonly property bool matched: !!target && width===target.logical.width && height===target.logical.height
    readonly property bool editing: idle && (!original || raw) && matched
    readonly property bool allowed: !closed && live && !waiting && seconds>0 && matched && !debounce.running
    focus: true

    function end(kept, message) {
        if(closed) return
        closed=true
        watchdog.stop()
        clock.stop()
        worker.stdinEnabled=false
        finished(kept,message)
    }
    function stop() { end(false,"") }
    function fail() { end(false,"The TV changed or disconnected. Select it again in Displays.") }
    function sameBox(a,b) {
        if (a===null || b===null) return a===b
        return a && b && a.x===b.x && a.y===b.y && a.width===b.width && a.height===b.height
    }
    function validBox(a,d) {
        if (a===null) return true
        return a && [a.x,a.y,a.width,a.height].every(Number.isInteger)
            && a.x>=0 && a.y>=0 && 2*a.width>=d.width && 2*a.height>=d.height
            && a.x+a.width<=d.width && a.y+a.height<=d.height
    }
    function send(op) {
        if(closed || waiting || !worker.running) return
        const msg={op,token}
        if(op==="try") msg.rect=wanted
        waiting=op
        watchdog.restart()
        worker.write(JSON.stringify(msg)+"\n")
    }
    function adjust() {
        if(!idle || !matched || raw || !original) return
        deadline=Date.now()+180000
        seconds=180
        clock.start()
        send("adjust")
    }
    function begin(box) {
        if(!idle || !matched || editing!==!!box || !validBox(box,target.logical)) return
        if(raw && Date.now()>=deadline) { dismiss();return }
        wanted=box
        deadline=Date.now()+15000
        seconds=15
        clock.start()
        send(box?"try":"reset")
    }
    function tick() {
        seconds=Math.min(seconds,Math.max(0,Math.ceil((deadline-Date.now())/1000)))
        if(!seconds && (live || raw) && !waiting) send("undo")
    }
    function keep() {
        tick()
        if(allowed) send("keep")
    }
    function dismiss() {
        if((live || raw) && !waiting) send("undo")
        else if(waiting!=="keep") stop()
    }
    function receive(line) {
        if(closed) return
        let data
        try { data=JSON.parse(line) } catch(e) { fail(); return }
        const t=data?.target
        if(!t) { end(false,data?.notice || "This TV is unavailable.");return }
        const d=t.logical
        if(t.version!==1 || t.port!==port || !t.token || (layoutToken && t.token!==layoutToken)
           || !d || !Number.isInteger(d.width) || !Number.isInteger(d.height)
           || d.width<320 || d.height<240 || !validBox(data.active,d) || !validBox(data.offer,d)
           || !Number.isInteger(data.seconds) || data.seconds<0 || data.seconds>15 || !data.token
           || (target && JSON.stringify(t)!==JSON.stringify(target))) {fail();return}
        watchdog.stop()
        const op=waiting
        notice=data.notice || ""
        if(!target) {
            if(data.seconds || data.kept || data.reset || data.editing) {fail();return}
            weak=data.weak
            original=data.active
            saved=!!original && sameBox(original,data.offer)
            grid.offer=data.offer
            if(!original && !data.offer && !weak && validBox(data.startingEdges,d))
                grid.startingEdges=data.startingEdges
            target=t
            if(!matched) settle.restart()
        }
        if(data.kept) {
            if(op!=="keep" || !live || data.seconds || !sameBox(data.active,wanted)) {fail();return}
            end(true,notice)
            return
        }
        if(data.editing) {
            if(!matched || live || !original || data.active!==null || data.seconds || data.reset
               || !sameBox(data.edges,original) || !Number.isInteger(data.editSeconds)
               || data.editSeconds<=0 || data.editSeconds>180
               || (!raw && (op!=="adjust" || data.token===token))
               || (raw && token!==data.token)) {fail();return}
            if(op==="undo" || op==="try") {watchdog.restart();return}
            token=data.token
            deadline=Math.min(deadline,Date.now()+1000*data.editSeconds)
            if(!raw) grid.offer=data.edges
            raw=true
            waiting=""
            tick()
            grid.item?.forceActiveFocus()
            return
        }
        if(data.seconds) {
            // Only acknowledge our exact trial, never adopt an unrelated one.
            if(!matched || !sameBox(wanted,data.active) || data.reset!==!wanted
               || (!live && (op!=="try" && op!=="reset" || data.token===token))
               || (live && data.token!==token)) {fail();return}
            if(op==="undo" || op==="keep") {watchdog.restart();return}
            token=data.token
            raw=false
            seconds=Math.min(seconds,data.seconds)
            deadline=Math.min(deadline,Date.now()+1000*seconds)
            waiting=""
            if(!live) {
                debounce.restart()
                live=true
                undo.forceActiveFocus(Qt.TabFocusReason)
            }
            tick()
            return
        }
        if(data.reset || !sameBox(data.active,original)) {fail();return}
        clock.stop()
        live=false
        raw=false
        seconds=0
        token=data.token
        waiting=""
        if(grid.item && notice) grid.item.note=notice
        if(original) cancel.forceActiveFocus(Qt.TabFocusReason)
        else if(grid.item) grid.item.forceActiveFocus()
    }
    onMatchedChanged: if(target && !matched && !closed) settle.restart()
    Component.onCompleted: {
        let args=["python3","-B",rootPath+"/hardware/lib/tv_controller.py",port]
        if(layoutToken) args.push(layoutToken)
        worker.command=args
        watchdog.start()
        worker.running=true
    }
    Keys.onEscapePressed: event=>{ if(!event.isAutoRepeat) dismiss(); event.accepted=true }
    Process {
        id:worker
        stdinEnabled:true
        stdout:SplitParser { onRead: data=>page.receive(data) }
        Component.onDestruction: stdinEnabled=false
        onExited: if(!page.closed) page.fail()
    }
    Timer { id:watchdog; interval:4500; onTriggered:page.fail() }
    Timer { id:settle; interval:350; onTriggered:if(!page.matched) page.fail() }
    Timer { id:debounce; interval:400 }
    Timer { id:clock; interval:100; repeat:true; onTriggered:page.tick() }

    Loader {
        id:grid
        anchors.fill:parent
        property var offer:null
        property var startingEdges:null
        active: !!page.target && (!page.original || page.raw) && !page.closed
        visible:page.editing
        focus:visible
        sourceComponent:Picker {
            objectName:"grid"
            target:Object.assign({},page.target,{offer:grid.offer, startingEdges:grid.startingEdges})
            editSeconds:page.raw?page.seconds:0
            Component.onCompleted:if(page.raw) note=""
            onTryFit:page.begin(box)
            onCancel:page.dismiss()
            onDismiss:page.dismiss()
        }
    }
    Corners {
        visible:page.live
        anchors.fill:parent
        k:Math.min(width/1100,height/620)
    }
    component Action: Chip { height:44;size:16 }
    Item {
        id:dialog
        visible: !page.closed && page.matched && (page.live || (page.idle && !!page.original && !page.raw))
        width:570; height:page.live?224:254
        scale:Math.min(1.4,page.width/940,page.height/560)
        anchors.centerIn:parent
        Prism { anchors.fill:parent; body:"#091628"; edge:page.live?"#ffca65":"#63f6f5"; side:"#b58bff" }
        Ink {
            x:30;y:25;pixels:23;font.weight:Font.Bold;width:510;maximumLineCount:1;elide:Text.ElideRight
            text:!page.live?(page.saved?"Saved fit":"Current fit")+"  ·  "+page.target?.label:!page.wanted?"Remove this TV’s fit?":"Can you see the whole desktop?"
        }
        Ink {
            visible:!page.live
            x:30;y:64;width:510;pixels:16;font.weight:Font.Bold
            color:page.notice?"#ffda80":"#63f6f5"
            text:page.notice || (page.target?.port+"   ·   "+page.original?.width+" × "+page.original?.height+" visible")
        }
        Ink {
            x:30;y:page.live?65:110;width:510;pixels:16;color:"#c9dbeb"
            text: !page.live ? "Adjust shows the original picture for up to 3 minutes while you move the edges. Cancel restores your fit."
                  : !page.wanted ? "Choose Keep reset to forget this fit at this resolution. Undo restores your previous fit."
                  : page.weak ? "This TV has no unique ID, so confirm the fit each time it reconnects."
                  : "Keep to use this fit whenever this TV reconnects. Fullscreen games use the same edges."
        }
        Ink {
            x:30;y:152; height:44;width:201;color:"#ffda80";pixels:16;font.weight:Font.Bold
            visible:page.live
            text:"Reverts in "+page.seconds+" s"
        }
        Row {
            visible:page.live
            y:152; anchors.right:parent.right; anchors.rightMargin:30;spacing:12
            Action {
                objectName:"keep";primary:true;width:144;enabled:page.allowed
                text:page.wanted?"Keep":"Keep reset";onClicked:page.keep()
            }
            Action {
                id:undo;objectName:"undo";picked:true;width:110;enabled:!page.waiting
                text:page.original?"Undo":"Adjust";onClicked:page.dismiss()
            }
        }
        Row {
            visible:!page.live
            y:182; anchors.right:parent.right; anchors.rightMargin:30;spacing:12
            Action { id:cancel;objectName:"cancel-fit";text:"Cancel";width:106;onClicked:page.stop() }
            Action { objectName:"clear";text:"Try reset";width:122;onClicked:page.begin(null) }
            Action { objectName:"adjust";primary:true;text:"Adjust";width:122;onClicked:page.adjust() }
        }
        Rectangle {
            visible:page.live
            x:30;y:207;width:510*page.seconds/15;height:3;color:"#ffca65"
        }
    }
}
