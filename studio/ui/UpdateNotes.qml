import QtQuick
import QtQuick.Controls
import "adaptive" as A

// The update notes, beside the update or on their own later. Every line stays where its author broke it.
// The words change only with the release, so a refresh never moves the reader.
// Two sections or more get a TL;DR: beside the notes when there is room, above them when there is not.
Item {
    id:reader
    required property var controls
    readonly property string source:JSON.stringify(controls.leaflet)
    readonly property var blocks:JSON.parse(source)
    readonly property bool compact:controls.narrow
    readonly property bool calm:controls.app.calm
    readonly property int margin:compact?10:24
    readonly property real page:width-2*margin-10
    // The longest line, in letters' own size. A paragraph on one long line wraps at a readable width.
    readonly property real longest:{
        let widest=1
        for(const block of blocks)for(const row of block.rows)
            if(row[0]==="text")widest=Math.max(widest,measure.advanceWidth(row[2])/20+Math.max(0,row[1]-2)*0.42)
        return Math.min(widest,40)
    }
    // One size for all of them: the largest at which the longest line still fits. A very large window gets larger type.
    readonly property int size:Math.max(14,Math.min(18+Math.max(0,Math.min(6,Math.floor((page-1340)/110))),Math.floor(page/longest)))
    readonly property real type:Math.max(1,size/18)
    readonly property real words:Math.ceil(longest*size*1.01)+6
    readonly property real column:beside?words:page

    // Every section in reading order: {block, row, heading, short}. A release somebody skipped has its name above its own.
    readonly property var sections:blocks.reduce((all,block,n)=>all.concat((block.sections||[]).map(s=>Object.assign({block:n},s))),[])
    readonly property bool listed:sections.length>1
    readonly property real spare:page-words
    readonly property bool beside:listed&&!compact&&spare>=280
    readonly property real gap:Math.max(40,Math.min(72*type,spare*.12))
    readonly property int inset:beside?margin-8:14

    // How much of the notes is still under the edge.
    readonly property real below:sheet.y+sheet.height-view.contentY-view.height
    property int current:0
    property int going:-1
    property real tail:0

    FontMetrics {id:measure;font.family:"Inter";font.pixelSize:20}
    function lead(block,row){
        // The first part of the newest release is the headline.
        if(block)return false
        const rows=blocks[0].rows, first=rows.findIndex(r=>r[0]==="heading")
        if(first<0||row<first)return false
        const next=rows.findIndex((r,n)=>n>first&&r[0]==="heading")
        return next<0||row<next
    }
    // Where the notes stand when section N is the one being read. The first one keeps the release's name above it.
    function place(n){
        const s=sections[n], row=parts.itemAt(s?.block)?.lines.itemAt(s.row)
        return !n||!row?0:Math.max(0,row.mapToItem(sheet,0,0).y+sheet.y-inset)
    }
    function mark(){
        if(!listed)return
        if(going>=0){current=going;return}
        let n=sections.length-1
        while(n&&place(n)>view.contentY+view.height*.12)n--
        current=n
    }
    function settle(){
        tail=listed?place(sections.length-1):0
        mark()
    }
    function go(n){
        glide.stop()
        const y=place(n)
        going=current=n
        if(calm){view.contentY=y;going=-1;return}
        glide.to=y
        glide.duration=Math.min(700,260+Math.abs(y-view.contentY)*.14)
        glide.start()
    }
    property int matchLine:-1
    property int matchEnd:matchLine
    function revealMatch(){
        if(matchLine<0)return
        const row=parts.itemAt(0)?.lines.itemAt(matchLine)
        if(!row)return
        glide.stop()
        settle()
        const target=row.mapToItem(sheet,0,0).y+sheet.y-Math.min(view.height*.2,70)
        view.contentY=Math.max(0,Math.min(view.contentHeight-view.height,target))
    }
    function start(){view.forceActiveFocus()}
    onSourceChanged:{glide.stop();going=-1;view.contentY=0;soon.restart()}
    Timer {id:soon;interval:0;onTriggered:reader.settle()}
    NumberAnimation {
        id:glide
        target:view;property:"contentY";easing.type:Easing.InOutCubic
        onStopped:{reader.going=-1;reader.mark()}
    }
    Flickable {
        id:view;objectName:"update-notes"
        anchors.fill:parent;anchors.topMargin:reader.listed&&!reader.beside?tldr.y+tldr.height+6:1;anchors.bottomMargin:1
        clip:true;boundsBehavior:Flickable.StopAtBounds
        // The last sections can reach the top too.
        contentWidth:width;contentHeight:Math.max(sheet.height+2*reader.margin,reader.listed?reader.tail+height:0)
        activeFocusOnTab:true
        Accessible.role:Accessible.Document;Accessible.name:"Update notes"
        function go(by){
            glide.stop()
            contentY=Math.max(0,Math.min(Math.max(0,contentHeight-height),contentY+by))
        }
        onContentYChanged:reader.mark()
        onHeightChanged:soon.restart()
        onMovementStarted:glide.stop()
        Keys.onDownPressed:go(60)
        Keys.onUpPressed:go(-60)
        Keys.onSpacePressed:go(height*.85)
        Keys.onPressed:event=>{
            const by={[Qt.Key_PageDown]:height*.85,[Qt.Key_PageUp]:-height*.85,[Qt.Key_Home]:-contentHeight,[Qt.Key_End]:contentHeight}[event.key]
            if(by){go(by);event.accepted=true}
        }
        ScrollBar.vertical:ScrollBar {
            parent:reader
            x:reader.beside?reader.margin+reader.column+14:reader.width-width;y:view.y;height:view.height
        }
        Column {
            id:sheet
            x:reader.margin;y:reader.listed&&!reader.beside?14:reader.margin;width:reader.column
            onHeightChanged:soon.restart()
            Repeater {
                id:parts
                model:reader.blocks
                Column {
                    id:block
                    required property var modelData
                    required property int index
                    property alias lines:lines
                    width:sheet.width
                    Item {visible:!!block.index;width:1;height:34}
                    Rectangle {visible:!!block.index;width:parent.width;height:1;color:"#44637b"}
                    Item {visible:!!block.index;width:1;height:26}
                    Repeater {
                        id:lines
                        model:block.modelData.rows
                        A.Label {
                            required property var modelData
                            required property int index
                            readonly property string kind:modelData[0]
                            readonly property bool lead:reader.lead(block.index,index)
                            readonly property real indent:kind==="heading"?0:Math.max(0,modelData[1]-2)*reader.size*.42
                            // The list beside the notes already says the short line.
                            readonly property bool matched:block.index===0&&reader.matchLine>=0&&index>=reader.matchLine&&index<=reader.matchEnd
                            visible:matched||kind!=="short"||!reader.beside
                            Loader {
                                active:parent.matched;z:-1
                                x:-5;width:parent.width+10;height:parent.height
                                sourceComponent:Rectangle {
                                    radius:4;color:"#194058"
                                    Rectangle {width:2;height:parent.height;color:"#7effd8"}
                                }
                            }
                            x:indent;width:parent.width-indent
                            height:kind==="gap"?Math.round(reader.size*(lead?1.5:1.35)):implicitHeight
                            text:modelData[2]
                            wrapMode:Text.Wrap;fontSizeMode:Text.FixedSize;elide:Text.ElideNone
                            lineHeight:kind==="text"||kind==="short"?1.38:1.2
                            font.pixelSize:kind==="heading"?(lead?(reader.compact?25:32):20)*reader.type:kind==="title"?15*reader.type:reader.size
                            font.weight:kind==="text"||kind==="short"?Font.Normal:Font.DemiBold
                            color:kind==="title"?"#92e6ed":kind==="heading"?(lead?"#f1fcff":"#83f3da"):lead||kind==="short"?"#ecf8ff":"#c5dcea"
                            bottomPadding:kind==="heading"?(lead?8:3):0
                            // More below: the last lines fade instead of being cut.
                            opacity:Math.max(0,Math.min(1,Math.max((view.contentY+view.height-sheet.y-block.y-y-Math.min(height,reader.size*1.7))/58,1-reader.below/40)))
                        }
                    }
                }
            }
        }
    }
    UpdateTldr {
        id:tldr;objectName:"update-tldr"
        visible:reader.listed
        x:reader.beside?reader.margin+reader.column+reader.gap:reader.margin
        y:reader.beside?reader.margin:12
        width:reader.beside?Math.min(560*reader.type,reader.spare-reader.gap+10):reader.width-2*reader.margin
        height:reader.beside?reader.height-2*reader.margin:Math.min(implicitHeight,Math.max(70,reader.height*.24))
        blocks:reader.blocks;sections:reader.sections;current:reader.current
        beside:reader.beside;calm:reader.calm;type:reader.type
        onPicked:n=>reader.go(n)
    }
}
