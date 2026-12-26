import QtQuick
import QtQuick.Controls
import QtQuick.Window
import Quickshell

// What every page with a build of its own does the same way (ActionPage.qml, EnergyPage.qml): it reads its settings and its
// owner's words, saves, undoes, asks again when things can have changed, and shows the setting a search named.
Item {
    id:panel
    required property var editorView
    readonly property var app:editorView.app
    readonly property var host:editorView.host
    readonly property var page:editorView.page
    readonly property var plan:page.action_page||page.own_page||({})
    // Where the page scrolls, for a setting that has to be shown.
    property Flickable scroll
    property Item stack
    // The settings a page shows in a way of its own. The rest are rows.
    property var taken:[]
    readonly property color tint:plan.color||"#63f6f5"
    readonly property color side:plan.side||"#bc90ff"
    readonly property bool narrow:width<1150
    readonly property bool busy:host.writing||!!page.facts_pending
    readonly property var fields:{
        app.revision
        const result={}
        for(const o of app.options(page))result[o.key]=Object.assign({},o)
        return result
    }
    // The owner's last answer stays up while the next one is on its way.
    property var said:page.state||null
    readonly property var answer:page.state||null
    onAnswerChanged:if(answer)said=answer
    readonly property var off:said?.off||({})
    property var groups:{
        app.revision
        return (page.sections||[]).map(s=>({title:s.title||"",closed:!!s.collapsed,
            keys:s.options.map(o=>o.key).filter(k=>!taken.includes(k))})).filter(g=>g.keys.length)
    }
    property var opened:({})
    property string attempted:""
    function problem(key){return app.errors[app.rowId(page,{key})]||""}
    function pending(key){return !!app.pending[app.rowId(page,{key})]}
    function act(o){
        if(busy)return
        attempted=o.key
        app.write("action",undefined,false,false,page,o)
    }
    property int saves:0
    function save(o,v){
        if(busy||!o.can_set||v===o.current)return
        saves++
        attempted=o.key
        app.write("set",v,false,false,page,o)
    }
    // Undo takes back the newest change: Studio's history is in that order.
    readonly property string last:{
        const ids={}
        for(const k in fields)ids[app.rowId(page,{key:k})]=k
        return ids[Object.keys(app.history).reverse().find(id=>ids[id])]||""
    }
    property string undoes:fields[last]?.short_label||fields[last]?.label||""
    function undo(){revert()}
    function revert(){
        if(busy||!last)return
        const o=fields[last], prior=app.history[app.rowId(page,o)]
        attempted=o.key
        app.write(app.undoUsesReset(o,prior)?"unset":"set",prior.value,true,false,page,o)
    }
    // Asked again when it can have changed: the window comes back from what a button opened, or the owner named the time.
    property double asked:0
    function look(){
        if(!page.reads||page.facts_pending||app.waitingFactsRequest)return
        asked=Date.now()
        app.waitingFactsRequest=true
        app.refreshFacts(page,app.generation,()=>{app.waitingFactsRequest=false})
    }
    // A busy computer can keep the owner from answering in time, so it is asked a few times more.
    readonly property bool unheard:!!page.reads&&!page.facts_pending&&(!!page.fact_error||!!plan.state&&!page.state)
    property int tries:0
    onUnheardChanged:if(!unheard)tries=0
    Timer {
        interval:2000;repeat:true
        running:panel.visible&&panel.unheard&&panel.tries<5&&!panel.app.waitingFactsRequest
        onTriggered:{panel.tries++;panel.look()}
    }
    readonly property bool front:Window.active
    onFrontChanged:if(front&&visible&&Date.now()-asked>1500)look()
    Component.onCompleted:{asked=Date.now();Qt.callLater(arrive)}
    Timer {
        interval:Math.max(500,Math.min(2147000000,(panel.said?.until||0)*1000-Date.now()+500))
        running:panel.visible&&!!panel.said?.until&&panel.said.until*1000>Date.now()
        onTriggered:panel.look()
    }
    // A search or a link that named one thing on the page shows it.
    property string found:""
    function arrive(){
        const key=app.option.key
        if(host.origin!=="index"&&Quickshell.env("STUDIO_KEY")!==key)return
        const home=groups.find(g=>g.keys.includes(key))
        if(home?.closed)opened=Object.assign({},opened,{[home.title]:true})
        found=key
        Qt.callLater(()=>{
            const item=where(key)
            if(item)reveal(item)
        })
        seen.restart()
    }
    Timer {id:seen;interval:2600;onTriggered:panel.found=""}
    Connections {target:panel.app;function onTokenChanged(){Qt.callLater(panel.arrive)}}
    // The part of the page that holds a setting. Each page knows its own.
    function where(key){return null}
    function reveal(item){
        if(!scroll||!stack)return
        const y=item.mapToItem(stack,0,0).y
        if(y<scroll.contentY)scroll.contentY=y
        else if(y+item.height>scroll.contentY+scroll.height)scroll.contentY=Math.max(0,Math.min(y,y+item.height-scroll.height+8))
    }
}
