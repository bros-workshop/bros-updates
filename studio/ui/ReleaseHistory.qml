import QtQuick
import QtQuick.Controls
import "adaptive" as A

// Only the standalone reader gets an archive. The update itself always shows its own notes.
Item {
    id:page
    required property var controls
    readonly property int pad:controls.narrow?10:24
    readonly property string installed:controls.leaflet[0]?.tag||""
    property var releases:[]
    property var choice:null
    property bool browsing:false
    property string message:""
    property bool loading:false
    // Match whats_new.search_notes without changing the signed text shown in the reader.
    function normalize(text){
        return text.trim().toLowerCase().replace(/\s+/g," ").replace(/[‘’]/g,"'")
            .replace(/[‐‑]/g,"-").replace(/\bwi(?:- ?| )?fi\b/g,"wi-fi")
    }
    readonly property string query:normalize(search.text)
    readonly property var results:{
        if(!query)return releases
        const hits=[]
        for(const release of releases){
            const passages=findPassages(release.rows)
            if(!passages.length)continue
            // Preserve the original preview: a body line, then a wrapped phrase, then a heading.
            const first=passages.find(p=>p.matchEnd===undefined&&release.rows[p.match][0]==="text")
                ||passages.find(p=>p.matchEnd!==undefined)||passages[0]
            hits.push(Object.assign({},release,first,{passages}))
        }
        return hits
    }
    // One stop per starting line, even if a word repeats. A wrapped match must start
    // on that line and end on its last highlighted line, never in a new list item.
    function findPassages(rows){
        const found=[]
        for(const [match,row] of rows.entries()){
            const line=normalize(row[2])
            if(line.includes(query)){
                found.push({match,preview:row[2]})
                continue
            }
            if(row[0]!=="text"||(!query.includes(" ")&&!query.includes("wi-fi")))continue
            let preview=row[2]
            for(let end=match+1;end<rows.length;++end){
                const [kind,indent,more]=rows[end]
                if(kind!=="text"||/^[-•] /.test(more))break
                preview+=" "+more
                const joined=normalize(preview), at=joined.indexOf(query)
                if(at>=0&&at<line.length){
                    found.push({match,matchEnd:end,preview})
                    break
                }
                if(joined.length-line.length>=query.length)break
            }
        }
        return found
    }
    property int position:0
    readonly property var passage:choice?.passages?.[position]
    readonly property int total:choice?.passages?.length||0
    function step(by){
        position=(position+by+total)%total
        Qt.callLater(notes.revealMatch)
    }
    Keys.onPressed:event=>{
        if(!steps.visible||event.key!==Qt.Key_F3||(event.modifiers&~Qt.ShiftModifier))return
        step(event.modifiers&Qt.ShiftModifier?-1:1)
        event.accepted=true
    }
    function clearSearch(){search.clear();search.forceActiveFocus()}
    Keys.onShortcutOverride:event=>{if(browsing&&event.key===Qt.Key_Escape&&search.text)event.accepted=true}
    Keys.onEscapePressed:event=>{
        if(browsing&&search.text)clearSearch()
        else event.accepted=false
    }
    function start(){notes.start()}
    function browse(){
        browsing=true
        search.forceActiveFocus(Qt.TabFocusReason)
        if(releases.length||loading)return
        loading=true
        message="Reading releases…"
        controls.app.run(["release-history"], reply=>{
            if(!page)return
            loading=false
            releases=reply.releases||[]
            message=releases.length?"":"Couldn’t read release history. Try opening the notes again."
        })
    }
    function read(block){
        position=block?.passages?.findIndex(p=>p.match===block.match)??0
        choice=block
        browsing=false
        start()
        if(block?.match!==undefined)Qt.callLater(notes.revealMatch)
    }
    Row {
        id:bar
        readonly property bool compact:page.width<500
        x:page.pad;y:10;spacing:8
        A.Chip {
            objectName:"current-release"
            Accessible.name:"Installed notes"
            text:bar.compact?"Installed":"Installed notes";picked:!page.browsing&&!page.choice
            onClicked:page.read(null)
        }
        A.Chip {
            objectName:"release-history"
            Accessible.name:"Release history"
            text:bar.compact?"History":"Release history";picked:page.browsing||!!page.choice
            onClicked:page.browse()
        }
    }
    Row {
        id:steps;objectName:"match-steps"
        readonly property bool small:page.width<760
        visible:!page.browsing&&page.total>1
        x:page.width-page.pad-width;y:bar.y;spacing:small?4:8
        A.Chip {
            objectName:"previous-match";text:steps.small?"↑":"↑  Previous"
            width:steps.small?34:implicitWidth
            Accessible.name:"Previous match";hint:"Previous match   ·   Shift+F3"
            onClicked:page.step(-1)
        }
        A.Label {
            objectName:"match-count"
            width:steps.small?48:96;height:bar.height
            text:(steps.small?"":"Match ")+(page.position+1)+" of "+page.total
            horizontalAlignment:Text.AlignHCenter;color:"#7effd8";font.weight:Font.DemiBold
        }
        A.Chip {
            objectName:"next-match";text:steps.small?"↓":"Next  ↓"
            width:steps.small?34:implicitWidth
            Accessible.name:"Next match";hint:"Next match   ·   F3"
            onClicked:page.step(1)
        }
    }
    A.Label {
        objectName:"release-context"
        x:bar.x+bar.width+8;y:bar.y;height:bar.height
        width:(steps.visible?steps.x-10:parent.width-page.pad)-x
        visible:width>=64
        text:page.browsing?(page.query?list.count+(list.count===1?" release":" releases"):"Stored on this PC"):
            width<152?(page.choice?.tag||page.installed):
            page.choice&&page.choice.tag!==page.installed?"Archive   ·   "+page.choice.tag:"Installed   ·   "+page.installed
        horizontalAlignment:Text.AlignRight;color:"#92e6ed";font.weight:Font.DemiBold
    }
    Rectangle {x:page.pad;y:bar.y+bar.height+10;width:parent.width-2*x;height:1;color:"#344e66"}
    UpdateNotes {
        id:notes
        matchLine:page.passage?.match??-1
        matchEnd:page.passage?.matchEnd??matchLine
        visible:!page.browsing
        y:bar.y+bar.height+11;width:parent.width;height:parent.height-y
        controls:({app:page.controls.app,narrow:page.controls.narrow,leaflet:page.choice?[page.choice]:page.controls.leaflet})
    }
    TextField {
        id:search;objectName:"release-search"
        visible:page.browsing
        x:page.pad;y:bar.y+bar.height+20;width:parent.width-2*x;height:38
        leftPadding:12;rightPadding:clearButton.visible?clearButton.width+16:12
        placeholderText:"Search release notes by topic or command"
        Accessible.name:"Search release notes"
        placeholderTextColor:"#99bdce";color:"#f4fbff";font.pixelSize:15;font.family:"Inter"
        selectByMouse:true
        background:Rectangle {radius:7;color:"#081321";border.width:search.activeFocus?2:1;border.color:search.activeFocus?"#75ede6":"#314f65"}
        onTextChanged:{list.currentIndex=0;list.positionViewAtBeginning()}
        onAccepted:list.currentItem?.click()
        Keys.onDownPressed:if(list.count)list.forceActiveFocus(Qt.TabFocusReason)
        A.Chip {
            id:clearButton;objectName:"clear-release-search"
            visible:!!search.text;anchors.right:parent.right;anchors.rightMargin:5;anchors.verticalCenter:parent.verticalCenter
            text:"Clear";height:28;quiet:true
            onClicked:page.clearSearch()
        }
    }
    A.Label {
        visible:page.browsing&&(!!page.message||(!list.count&&!!page.query))
        width:parent.width-2*page.pad;anchors.centerIn:parent
        horizontalAlignment:Text.AlignHCenter;text:page.message||"No matching release notes. Try fewer words or clear the search.";wrapMode:Text.Wrap
    }
    ListView {
        id:list;objectName:"release-list"
        visible:page.browsing
        x:page.pad;y:search.y+search.height+8;width:parent.width-2*x;height:parent.height-y-10
        clip:true;boundsBehavior:Flickable.StopAtBounds
        model:page.results;activeFocusOnTab:true
        Accessible.role:Accessible.List;Accessible.name:"BrOS release history"
        ScrollBar.vertical:ScrollBar {}
        highlightMoveDuration:0
        Keys.onReturnPressed:currentItem?.click()
        Keys.onSpacePressed:currentItem?.click()
        Keys.onPressed:event=>{
            if(event.key===Qt.Key_Up&&currentIndex===0)search.forceActiveFocus()
            else if(event.key===Qt.Key_Home)currentIndex=0
            else if(event.key===Qt.Key_End)currentIndex=count-1
            else return
            event.accepted=true
        }
        delegate:AbstractButton {
            id:row
            required property int index
            required property var modelData
            readonly property bool tight:width<620
            readonly property bool marked:hovered||(list.activeFocus&&ListView.isCurrentItem)
            readonly property bool here:modelData.tag===page.installed
            readonly property color tint:here?"#7effd8":Qt.hsla(.51+.24*(index%13)/12,.92,.73,1)
            width:list.width-12;height:tight?64:54
            focusPolicy:Qt.NoFocus;hoverEnabled:true
            enabled:!!modelData.preview
            text:modelData.tag.slice(1)+(here?"    Installed":"")
            Accessible.name:text+", "+summary.text
            onClicked:{list.currentIndex=index;page.read(modelData)}
            HoverHandler {cursorShape:Qt.PointingHandCursor}
            background:Rectangle {
                color:row.marked?"#183049":"transparent";radius:5
                Rectangle {x:17;width:1;height:parent.height;color:Qt.alpha(row.tint,.38)}
                Rectangle {
                    x:13;y:(parent.height-height)/2;width:9;height:9;rotation:45
                    color:row.marked||row.here?row.tint:"#0b1929";border.color:row.tint
                    Rectangle {anchors.centerIn:parent;width:3;height:3;color:"#ffffff";visible:row.marked||row.here}
                }
            }
            contentItem:Item {
                A.Label {
                    x:36;y:row.tight?4:0;height:row.tight?28:parent.height;width:210
                    text:row.text;color:row.tint;font.pixelSize:16;font.weight:Font.DemiBold
                }
                A.Label {
                    id:summary
                    x:row.tight?36:248;y:row.tight?30:0;width:parent.width-x-32;height:row.tight?28:parent.height
                    text:{
                        const line=row.modelData.preview||"Notes unavailable"
                        const at=page.normalize(line).indexOf(page.query)
                        if(at<1||implicitMeasure.advanceWidth(line.slice(0,at+page.query.length))<=width-18)return line
                        const from=line.lastIndexOf(" ",Math.max(0,at-12))+1
                        return "… "+line.slice(at-from>24?at:from)
                    }
                    FontMetrics {id:implicitMeasure;font:summary.font}
                    color:row.marked?"#ffffff":"#c6daec";font.pixelSize:row.tight?14:16;fontSizeMode:Text.FixedSize
                }
                A.Label {
                    visible:row.enabled;anchors.right:parent.right;anchors.rightMargin:8;height:parent.height
                    text:"›";font.pixelSize:24;color:row.marked?row.tint:"#7191ad"
                }
            }
        }
    }
}
