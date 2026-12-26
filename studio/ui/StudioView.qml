import QtQuick
import QtQuick.Controls
import Quickshell
import Quickshell.Io
import "Nav.js" as Nav
import "StudioRoutes.js" as Routes
import "adaptive" as A
import "onepage" as P

FocusScope {
    id: shell
    focus:visible
    required property var studio
    required property var live
    signal refreshRequested()
    signal importRequested()
    signal defaultsRequested()
    signal exitRequested()
    readonly property bool toggles: Quickshell.env("STUDIO_SURFACE") === "toggles"
    property bool desktopSettings: false
    // A question of Studio's own lies over the page.
    property bool covered: false
    Process {
        running: true
        command: ["python3", "-IB", Quickshell.env("HYPRBRO_ROOT") + "/studio/system_controls.py", "desktop-capability"]
        stdout: StdioCollector { onStreamFinished: shell.desktopSettings = text.trim() === "1" }
    }
    // One tooltip serves the whole window. It wears the page's colors, not the toolkit's yellow.
    Component.onCompleted: {
        ToolTip.toolTip.palette.toolTipBase = "#203249"
        ToolTip.toolTip.palette.toolTipText = "#d3dff1"
    }
    readonly property string product: toggles ? "Toggles" : "Studio"
    readonly property bool split: width < 900
    readonly property int pad: split ? 12 : 21
    // "‹ Toggles" needs more room than "Studio" in a half-width window.
    readonly property int brandWidth: split ? (toggles ? 104 : 80) : 133
    readonly property int detailY: 124 + listHeight
    readonly property bool editing: mode === "edit"
    readonly property bool searching: mode === "index" && !!find.text.trim()
    // A page that declares `one_page` keeps every control on one scroll.
    readonly property bool paged: editing && !!studio.page.one_page
    readonly property bool detail: editing && !paged && (expanded || !focusEditor.supported)
    // Every other page lists its settings beside the editor.
    readonly property var siblings: {
        studio.revision
        return editing && !paged && !focusEditor.grouped ? Routes.index(studio.pages,"",studio.page.id).filter(r=>Nav.listed(r,studio.option.key)) : []
    }
    readonly property bool listed: siblings.length > 1
    readonly property bool listBeside: listed && width >= 1000
    readonly property int listWidth: listBeside ? 226 : 0
    readonly property int listHeight: listed && !listBeside ? (list.parted && list.count ? 86 : 44) : 0
    readonly property int detailX: listWidth
    readonly property string backLabel: overviewKey ? Nav.info(studio.page)[2] || "Back"
        : ({index:"Results",directory:"All controls"})[origin] || (toggles ? "Toggles" : "Studio")
    readonly property bool writing: Object.values(studio.pending).some(Boolean)
    property string mode: Quickshell.env("STUDIO_PAGE") ? "edit" : "home"
    property string category: ""
    property string origin: mode === "edit" && toggles ? "toggles" : "home"
    property string previous: ""
    property string priorQuery: ""
    property string priorPage: ""
    property int priorSelection: 0
    property bool expanded: false
    // A page's own details list also gives access to each original editor and reset.
    property string overviewKey: ""
    property bool single: false
    property alias query: find
    property alias editor: focusEditor
    property alias browser: index
    property alias landing: home
    readonly property var info: Nav.info(studio.page)
    readonly property var entries: {
        studio.revision
        return visible && mode === "index" ? Routes.index(studio.pages,find.text,category,studio.elsewhere,desktopSettings,studio.absent) : []
    }
    onSearchingChanged: if(searching) refreshRequested()
    // A shelf command can change the saved layout while Studio is open.
    // Read once on entering these results, never on each keystroke or a timer.
    readonly property bool meterResults: searching && entries.some(row => row.id === "topshelf.meter_layout")
    onMeterResultsChanged: if (meterResults) {
        const shelf = studio.pages.find(p => p.id === "topshelf")
        if (shelf?.reads && !(shelf.facts_pending && shelf.facts_requested)) {
            shelf.facts_requested = true
            studio.refreshFacts(shelf,studio.generation)
        }
    }
    function launch(args) {
        if (writing) return
        if (studio.spin) {studio.finishSpin(false,()=>launch(args));return}
        studio.stopAudition()
        Quickshell.execDetached([studio.rootPath + "/bin/bro"].concat(args))
    }
    // Found here, shown in the other window.
    function away(row) {return !!row?.page?.window&&(row.page.window!==product.toLowerCase()||!!row.page.own_editor)}
    function open(row) {
        if (!row || writing) return
        if (row.link) {if(row.link.args)launch(row.link.args);return}
        if (away(row)) {launch([row.page.window,row.page.id].concat(row.whole?[]:row.setting.key));return}
        if (studio.spin) {studio.finishSpin(false,()=>open(row));return}
        const p=studio.pages.find(x=>x.id===row.page.id)
        if (!p) return
        const o=studio.options(p).find(x=>x.key===row.setting.key)
        if (!o) return
        const wasSingle=editing&&single&&studio.page.id===p.id, overview=overviewKey
        if(!editing){
            origin=mode
            priorQuery=find.text
            priorPage=category
            priorSelection=index.selection
        }
        // The release notes are a page to read, from the list of details too.
        single=(wasSingle||!!row.single)&&!(p.id==="updates"&&o.key==="notes")
        overviewKey=wasSingle?overview:editing&&focusEditor.grouped&&studio.page.id===p.id?studio.option.key:""
        expanded=false
        mode="edit"
        find.clear()
        studio.home=false
        if(row.featured||row.whole) studio.openPage(p.id)
        else {
            const preview = p.id==="longboard" && o.key==="name" && !!row.choice && row.choice.value!==o.current
            studio.choose(p,o,row.choice?.value,preview)
            if(p.after_try?.status)studio.recover(p)
        }
        focusEditor.reset()
        if(p.one_page&&onePage.item)onePage.item.forceActiveFocus()
        else shell.forceActiveFocus()
        if(p.one_page&&!row.featured&&!row.whole){
            const target=row.piece?"@piece:"+row.piece:o.key
            if(onePage.item)onePage.item.arrival=target
            else arrival=target
        }
    }
    // A name in the menu opens the page itself.
    function openPage(id) {
        const p=studio.pages.find(x=>x.id===id)
        if(!p){
            const other=studio.elsewhere.find(x=>x.id===id)
            if(other)launch([other.window,id])
            return
        }
        const rows=Routes.index(studio.pages,"",id), first=key=>rows.find(r=>r.setting.key===key)
        const row=(p.main_controls||[]).map(first).find(Boolean)||first(p.pinned?.[0])||first(Nav.featuredOptions[id])
            ||rows.find(r=>["choice","toggle","slider","number","pool","multi","order"].includes(r.setting.type))||rows[0]
        if(row)open(Object.assign({},row,{choice:null,whole:!!p.one_page}))
    }
    // The page's own card shows how a job goes.
    Connections {
        target:shell.studio
        function onJobStarted(pageId) {
            shell.single=false
            shell.openPage(pageId)
        }
    }
    // The settings behind a grouped page open in the same editor, with their list.
    function behind() {
        const p=studio.page
        return Routes.index(studio.pages,"",p.id)
            .find(r=>!p.main_controls?.includes(r.setting.key)&&r.setting.type!=="action")
    }
    function details() {
        const rest=behind()
        if(rest)open(Object.assign({},rest,{choice:null,single:true}))
    }
    function select(key) {
        const p=studio.page, o=studio.options(p).find(x=>x.key===key)
        if(o)open({page:p,setting:o})
    }
    function browse(modeName,pageId="") {
        if(writing)return
        if(studio.spin){studio.finishSpin(false,()=>browse(modeName,pageId));return}
        if(editing) {
            if(modeName==="index"&&origin!=="index")previous=studio.token
            if(studio.deckPicker && focusEditor.draft)focusEditor.cancel()
        }
        studio.stopAudition()
        studio.hoverChoice=null
        live.close()
        single=false
        overviewKey=""
        if(modeName==="home"||modeName==="directory")previous=""
        mode=modeName
        studio.home=true
        category=pageId
        find.clear()
        index.selection=0
        if(modeName==="home")home.forceActiveFocus()
        else if(modeName==="directory")directory.forceActiveFocus()
        else shell.forceActiveFocus()
    }
    function search(){
        if(writing)return
        if(mode!=="index"||category) browse("index")
        find.forceActiveFocus()
        find.selectAll()
    }
    function back(){
        if(writing)return
        if(studio.spin){studio.finishSpin(false);return}
        if(studio.playingSound){studio.stopAudition();return}
        // The program in the picture had the keys: they come back first.
        if(editing && focusEditor.guestHeld){focusEditor.forceActiveFocus();return}
        // Escape takes the outfit off first. A second one leaves.
        if(editing && studio.fitting.wearing && !studio.fitting.atOnce){studio.fitting.putBack();return}
        if(editing && studio.deckPicker && focusEditor.draft){focusEditor.cancel();return}
        if(editing && focusEditor.rules?.cancelDraft())return
        if(editing && expanded){expanded=false;return}
        if(editing && !detail && focusEditor.draft){focusEditor.cancel();return}
        leave()
    }
    // One step back to wherever this was opened from.
    function leave(){
        if(writing&&!paged)return
        if(studio.spin){studio.finishSpin(false,()=>leave());return}
        studio.stopAudition()
        if(editing&&focusEditor.draft)focusEditor.cancel()
        if(editing && overviewKey){
            const key=overviewKey
            single=false;overviewKey=""
            select(key)
            overviewKey=""
            return
        }
        if(editing && origin==="index"){
            browse("index",priorPage)
            find.text=priorQuery
            index.selection=Math.min(priorSelection,Math.max(0,entries.length-1))
            find.forceActiveFocus()
        }else if(editing && origin==="directory") browse("directory")
        else if(mode==="index" && previous && previous===studio.token){
            mode="edit"
            find.clear()
            studio.home=false
            previous=""
            forceActiveFocus()
        }
        else if(!editing && mode==="index" && category && !toggles) browse("directory")
        else if(toggles){launch(["toggles"]);exitRequested()}
        else if(mode==="home")exitRequested()
        else browse("home")
    }
    Keys.onPressed: event=>{
        if(paged)return
        if((shell.mapHome||undoHome.visible)&&!find.activeFocus&&(event.modifiers&Qt.ControlModifier)&&event.key===Qt.Key_Z){
            home.undo()
            event.accepted=true
        }
        else if(!find.activeFocus&&((mode==="home"&&home.move(event.key))||(mode==="directory"&&directory.move(event.key))))event.accepted=true
        else if(mode==="index" && index.move(event.key)) event.accepted=true
        else if(editing&&!detail&&!find.activeFocus){
            if(focusEditor.grouped){
                if(event.modifiers&Qt.ControlModifier && event.key===Qt.Key_Z) {
                    focusEditor.group.undo()
                    event.accepted=true
                }
                return
            }
            if(event.modifiers&Qt.ControlModifier){
                if(event.key===Qt.Key_Z&&focusEditor.undo.enabled)focusEditor.undo.click()
                else if(event.key===Qt.Key_Return)focusEditor.saveDraft()
                else return
            }else if([Qt.Key_Right,Qt.Key_Left,Qt.Key_Down,Qt.Key_Up].includes(event.key)){
                const n=event.key===Qt.Key_Right||event.key===Qt.Key_Down?1:-1
                if(focusEditor.numeric)focusEditor.step(n)
                else focusEditor.move(focusEditor.visiblePage*focusEditor.capacity)
            }else return
            event.accepted=true
        }
    }
    // The part of the page that opens on the real desktop, in window coordinates. Empty most of the time.
    readonly property rect mirror:{
        const r=focusEditor.mirror
        return editing&&!paged&&r.width?Qt.rect(body.x+focusEditor.x+r.x,body.y+focusEditor.y+r.y,r.width,r.height):Qt.rect(0,0,0,0)
    }
    // The ground is painted around that opening.
    Repeater {
        model:[Qt.rect(0,0,shell.width,shell.mirror.y),
            Qt.rect(0,shell.mirror.y,shell.mirror.x,shell.mirror.height),
            Qt.rect(shell.mirror.x+shell.mirror.width,shell.mirror.y,shell.width-shell.mirror.x-shell.mirror.width,shell.mirror.height),
            Qt.rect(0,shell.mirror.y+shell.mirror.height,shell.width,shell.height-shell.mirror.y-shell.mirror.height)]
        Rectangle {required property rect modelData;x:modelData.x;y:modelData.y;width:modelData.width;height:modelData.height;color:"#081322"}
    }
    Rectangle {
        anchors.left:parent.left;anchors.right:parent.right;height:125
        gradient:Gradient {GradientStop {position:0;color:"#10283b"} GradientStop {position:1;color:"#081322"}}
    }
    readonly property bool mapHome:mode==="home"&&!toggles
    Row {
        id: head;x:shell.pad;y:10;height:38;spacing:7
        A.Chip {
            objectName:"showroom"
            width:shell.brandWidth;height:38
            text:shell.toggles?"‹ Toggles":shell.split?"Studio":"BrOS Studio"
            size:shell.split?16:18;picked:shell.mode==="home"||(!shell.toggles&&shell.mode==="index")
            onClicked:shell.toggles?(shell.editing && shell.origin==="toggles"?shell.back():shell.launch(["toggles"])):shell.browse("home")
        }
        A.Chip {
            id:allControls;visible:!shell.mapHome&&!shell.toggles
            width:shell.split?94:128;height:38;text:"All controls"
            picked:shell.mode==="directory"
            onClicked:shell.browse("directory")
        }
        TextField {
            id:find
            width:shell.width-shell.pad*2-shell.brandWidth-(shell.split?92:123)-14-(allControls.visible?allControls.width+7:0)-(undoHome.visible?undoHome.width+7:0);height:38
            leftPadding:10;rightPadding:10
            placeholderText:width>475?"Search settings    /    Try "+(shell.toggles?"“sleep” or “wake phrase”":"“meters” or “bigger text”"):width-leftPadding-rightPadding>=searchHint.advanceWidth?"Search settings":"Search"
            TextMetrics {id:searchHint;font:find.font;text:"Search settings"}
            Accessible.name:"Search settings"
            placeholderTextColor:"#99bdce";color:"#f4fbff";font.pixelSize:15;font.family:"Inter"
            selectByMouse:true
            background:Rectangle {radius:10;color:"#081321";border.width:find.activeFocus?2:1;border.color:find.activeFocus?"#75ede6":"#314f65"}
            onTextEdited:{
                if(shell.mode!=="index"||shell.category){
                    const term=text
                    if(shell.writing){text="";return}
                    shell.browse("index")
                    text=term
                    forceActiveFocus()
                }
                index.selection=0
            }
            Keys.onDownPressed:index.move(Qt.Key_Down)
            Keys.onUpPressed:index.move(Qt.Key_Up)
            onAccepted:if(shell.mode==="index")shell.open(index.current)
        }
        A.Chip {
            id:undoHome;objectName:"home-undo"
            visible:!shell.toggles&&!shell.editing&&!shell.mapHome
            width:shell.width<790?72:Math.min(230,shell.width*.2);height:38
            text:home.undoing?"Undoing…":home.last&&width>100?"↶  Undo "+home.last.setting.label:"↶  Undo"
            enabled:home.canUndo
            hint:home.last?"Undo "+home.last.setting.label+"  ·  Ctrl+Z":"No change to undo"
            onClicked:home.undo()
        }
        A.Chip {
            width:shell.split?92:123;height:38
            text:shell.toggles?"Studio ↗":"Toggles ↗"
            onClicked:shell.launch([shell.toggles?"studio":"toggles"])
        }
    }
    Item {
        id:body;x:shell.pad;y:58;width:shell.width-shell.pad*2
        height:shell.height-y-(warning.visible?36:12)
        A.Landing {id:home;anchors.fill:parent;visible:shell.mode==="home";host:shell}
        A.Directory {id:directory;landing:home;anchors.fill:parent;visible:shell.mode==="directory";host:shell}
        A.Browser {id:index;anchors.fill:parent;visible:shell.mode==="index";host:shell}
        A.Settings {id:list;visible:shell.listed;host:shell;rows:shell.siblings
            width:shell.listBeside?shell.listWidth-14:parent.width;height:shell.listBeside?parent.height:shell.listHeight-6}
        StudioEditor {
            id:focusEditor;visible:shell.editing&&!shell.paged;host:shell
            x:shell.listWidth;y:shell.listHeight;width:parent.width-x;height:parent.height-y
        }
        Loader {
            id:onePage;anchors.fill:parent;active:shell.paged
            sourceComponent:P.OnePage {app:shell.studio;host:shell;onDefaultsRequested:shell.defaultsRequested()}
            onLoaded:{
                item.forceActiveFocus()
                if(shell.arrival)item.arrival=shell.arrival
                else if(Quickshell.env("STUDIO_PAGE")===shell.studio.page.id&&!shell.arrived)item.arrival=Quickshell.env("STUDIO_KEY")||""
                shell.arrival="";shell.arrived=true
            }
        }
    }
    property string arrival:""
    property bool arrived:false
    A.Label {
        id:warning;x:shell.pad;y:parent.height-32;width:parent.width-x*2;height:28
        text:(shell.mapHome?home.problem:"")||shell.studio.status||"";visible:!!text&&!shell.detail
        color:"#ffd0a4";font.pixelSize:13
    }
}
