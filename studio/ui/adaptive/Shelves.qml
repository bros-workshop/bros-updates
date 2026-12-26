import QtQuick
import QtQuick.Controls as C
import QtQuick.Dialogs as Dialogs

// Pictures to pick from, on shelves that say whose they are. The label of the shelf in view stays at the top.
Item {
    id:shelves
    required property var editor
    readonly property var app:editor.app
    readonly property bool compact:editor.stacked
    readonly property int across:Math.max(2,Math.round(width/(compact?232:229)))
    readonly property real wide:Math.floor((width-10+gap)/across)-gap
    readonly property int gap:compact?7:9
    readonly property int tall:Math.round(wide*9/16)+27
    readonly property int labelHeight:compact?27:32
    // A reload empties the choices for a moment. The shelves keep what they had.
    property var shown:[]
    readonly property var choices:editor.choices
    onChoicesChanged:if(choices.length)shown=choices
    Component.onCompleted:if(choices.length)shown=choices
    function option(key) {return app.options(app.page).find(o=>o.key===key)||({})}
    readonly property var folders:{
        app.revision
        return option("wallpaper.folders").choices||[]
    }
    readonly property var lines:{
        const out=[]
        let y=0
        const add=(height,line)=>{out.push(Object.assign(line,{y,height}));y+=height}
        const rows=(tiles,group)=>{for(let i=0;i<tiles.length;i+=across)add(tall+gap,{kind:"tiles",group,tiles:tiles.slice(i,i+across)})}
        if(!shown.length)return out
        const all=shown.map((choice,at)=>({choice,at}))
        for(const [group,title] of [["deck","THIS DECK"],["collection","BrOS COLLECTION"],["yours","YOURS"]]){
            const mine=all.filter(x=>x.choice.group===group)
            // Ours first. Qt does not keep the order of equal ones.
            mine.sort((a,b)=>!!b.choice.pick-!!a.choice.pick||a.at-b.at)
            if(group!=="yours"){
                if(!mine.length)continue
                add(labelHeight,{kind:"shelf",group,title})
                rows(mine,group)
                continue
            }
            add(labelHeight,{kind:"shelf",group,title})
            const last={add:true}
            if(!mine.length&&folders.length<2){
                add(24,{kind:"note",group,text:app.options(app.page).find(o=>o.shelf==="yours"&&o.empty)?.empty||""})
                rows([last],group)
                continue
            }
            const left=mine.slice()
            const parts=folders.map(f=>({title:f.label,path:f.value,tiles:left.filter(x=>x.choice.folder===f.label)}))
            const placed=[].concat(...parts.map(p=>p.tiles)), rest=left.filter(x=>!placed.includes(x))
            const sets=rest.filter(x=>x.choice.kind==="set"), single=rest.filter(x=>x.choice.kind!=="set")
            if(single.length)parts.push({title:"One by one",tiles:single})
            if(sets.length)parts.push({title:"Your sets",tiles:sets})
            parts.forEach((part,i)=>{
                add(32,{kind:"folder",group,title:part.title,path:part.path||""})
                rows(i===parts.length-1?part.tiles.concat([last]):part.tiles,group)
            })
        }
        return out
    }
    readonly property real deep:lines.length?lines[lines.length-1].y+lines[lines.length-1].height:0
    // The label in view, and how far the next one has pushed it.
    readonly property var above:lines.filter(l=>l.kind==="shelf"&&l.y<=view.contentY).pop()||null
    readonly property var next:lines.find(l=>l.kind==="shelf"&&l.y>view.contentY)||null
    function lineOf(at) {return lines.find(l=>l.tiles?.some(t=>t.at===at))}
    function show(line,top) {
        if(!line)return
        const end=Math.max(0,deep-view.height)
        if(top)view.contentY=Math.min(end,line.y)
        else if(line.y-labelHeight<view.contentY)view.contentY=Math.max(0,line.y-labelHeight)
        else if(line.y+line.height>view.contentY+view.height)view.contentY=Math.min(end,line.y+line.height-view.height)
    }
    // Opens at the shelf somebody looked for, or at the picture in use.
    readonly property string sought:app.sought||""
    property bool opened:false
    function arrive() {
        if(!shown.length)return
        const shelf=sought&&option(sought).shelf
        if(shelf)show(lines.find(l=>l.kind==="shelf"&&l.group===shelf),true)
        else if(!opened)show(lineOf(shown.findIndex(c=>c.value===editor.saved)))
        opened=true
    }
    onSoughtChanged:Qt.callLater(arrive)
    onDeepChanged:if(!opened)Qt.callLater(arrive)
    // Arrow keys: along the row, or to the row above or below.
    function step(at,right,down) {
        const rows=lines.filter(l=>l.kind==="tiles"), here=rows.findIndex(l=>l.tiles.some(t=>t.at===at))
        if(here<0)return focusTile(rows[0]?.tiles[0]?.at??-1)
        const column=rows[here].tiles.findIndex(t=>t.at===at), flat=[].concat(...rows.map(l=>l.tiles)).filter(t=>!t.add)
        if(right)return focusTile(flat[flat.findIndex(t=>t.at===at)+right]?.at??at)
        const row=rows[here+down]
        if(row)focusTile(row.tiles[Math.min(column,row.tiles.length-1)]?.at??at)
    }
    function focusTile(at) {
        const line=lineOf(at)
        if(!line)return
        show(line)
        body.itemAt(lines.indexOf(line))?.item?.tiles.itemAt(line.tiles.findIndex(t=>t.at===at))?.forceActiveFocus(Qt.TabFocusReason)
    }
    component Caps:Label {font.pixelSize:12;font.weight:Font.Bold;font.letterSpacing:1.1;color:"#8fd6e0"}

    Column {
        id:head;visible:!shelves.compact;width:parent.width;height:visible?57:0
        Label {height:28;width:parent.width;text:"Pick a picture";font.pixelSize:18;font.weight:Font.DemiBold}
        Label {height:22;width:parent.width;text:shelves.editor.fits?"Click one to try it on your desktop.":"Click one to see it here, then save it.";font.pixelSize:14;color:"#a7ccdb"}
    }
    Label {
        visible:!shelves.shown.length;anchors.centerIn:parent
        text:shelves.editor.blocked?"Reading your pictures…":shelves.editor.opt.empty||""
    }
    Flickable {
        id:view
        y:head.height;width:parent.width;height:parent.height-y;clip:true
        contentWidth:width;contentHeight:shelves.deep;boundsBehavior:Flickable.StopAtBounds
        C.ScrollBar.vertical:C.ScrollBar {
            id:bar;width:7;padding:1;policy:view.contentHeight>view.height?C.ScrollBar.AlwaysOn:C.ScrollBar.AlwaysOff
            contentItem:Rectangle {radius:3;color:bar.pressed||bar.hovered?"#8fb4c6":"#3a5a72"}
        }
        Repeater {
            id:body
            model:shelves.lines
            Loader {
                id:place
                required property var modelData
                y:modelData.y;width:view.width;height:modelData.height
                // Only what is in view, or about to be, has pictures.
                active:y+height>view.contentY-300&&y<view.contentY+view.height+300
                sourceComponent:modelData.kind==="tiles"?tiles:modelData.kind==="folder"?folder:words
                readonly property var line:modelData
            }
        }
        Component {
            id:words
            Item {
                id:text;readonly property var line:parent?.line||({})
                Caps {visible:text.line.kind==="shelf";height:parent.height;text:text.line.title||""}
                Label {visible:text.line.kind==="note";height:20;width:parent.width;text:text.line.text||"";font.pixelSize:14;color:"#b4cddd"}
            }
        }
        Component {
            id:folder
            Item {
                id:own;readonly property var line:parent?.line||({})
                Label {id:named;height:28;width:Math.min(implicitWidth,parent.width-94);text:own.line.title||"";font.pixelSize:14;color:"#c9dde9";fontSizeMode:Text.FixedSize;elide:Text.ElideMiddle}
                Chip {
                    visible:!!own.line.path;x:named.width+9;y:1;height:26;width:70;size:12;quiet:true;text:"Remove"
                    enabled:!shelves.editor.blocked
                    hint:"Take this folder out of Yours. The pictures stay on your disk."
                    onClicked:shelves.app.write("set",own.line.path,false,false,shelves.app.page,shelves.option("wallpaper.folders"))
                }
            }
        }
        Component {
            id:tiles
            Item {
                id:row;readonly property var line:parent?.line||({tiles:[]})
                property alias tiles:some
                Repeater {
                    id:some
                    model:row.line.tiles.length
                    Loader {
                        required property int index
                        readonly property var spot:row.line.tiles[index]||({})
                        x:index*(shelves.wide+shelves.gap);width:shelves.wide;height:shelves.tall
                        sourceComponent:spot.add?another:picture
                    }
                }
            }
        }
        Component {
            id:picture
            C.AbstractButton {
                id:tile
                readonly property var spot:parent?.spot||({})
                readonly property var choice:spot.choice||({})
                readonly property bool on:choice.value===shelves.editor.opt.current
                readonly property bool kept:choice.value===shelves.editor.saved
                readonly property bool drafted:shelves.editor.draft&&choice.value===shelves.app.choice.value
                readonly property var sheets:choice.kind==="set"?(choice.thumbs||[]).slice(0,3):[choice.thumbs?.[0]||choice.preview?.image]
                readonly property int fan:sheets.length>1?6:0
                readonly property bool lit:on||drafted
                readonly property bool ringed:activeFocus&&focusReason!==Qt.MouseFocusReason
                focus:true;hoverEnabled:true;activeFocusOnTab:true
                enabled:!shelves.editor.blocked
                Accessible.name:(choice.label||"")+(sheets.length>1?", "+choice.files.length+" panels":"")+(on?", on your desktop":"")
                Accessible.description:choice.help||""
                onHoveredChanged:shelves.editor.pointed=hovered?spot.at:shelves.editor.pointed===spot.at?-1:shelves.editor.pointed
                onActiveFocusChanged:{
                    shelves.editor.focused=activeFocus?spot.at:shelves.editor.focused===spot.at?-1:shelves.editor.focused
                    if(ringed)shelves.show(shelves.lineOf(spot.at))
                }
                onClicked:shelves.editor.pick(choice)
                Keys.onLeftPressed:shelves.step(spot.at,-1,0)
                Keys.onRightPressed:shelves.step(spot.at,1,0)
                Keys.onUpPressed:shelves.step(spot.at,0,-1)
                Keys.onDownPressed:shelves.step(spot.at,0,1)
                Keys.onReturnPressed:click()
                background:Rectangle {
                    radius:7;color:tile.lit?"#17383f":tile.hovered?"#203249":"#152235"
                    border.width:1;border.color:tile.lit?"#63f6f5":tile.hovered?"#779bb0":"#344960"
                }
                contentItem:Item {
                    id:face
                    Item {
                        id:art;x:2;y:2;width:tile.width-4;height:tile.height-28
                        // A set is a stack of its first panels, the first one in front.
                        Repeater {
                            model:tile.sheets.length
                            Item {
                                required property int index
                                readonly property int at:tile.sheets.length-1-index
                                x:at*tile.fan+(tile.fan?2:0);y:(tile.sheets.length-1-at)*tile.fan+(tile.fan?2:0)
                                width:art.width-(tile.sheets.length-1)*tile.fan-(tile.fan?4:0);height:art.height-(tile.sheets.length-1)*tile.fan-(tile.fan?4:0)
                                Rectangle {visible:tile.fan>0;anchors.fill:parent;anchors.margins:-1;color:"#d3e4ee";opacity:at?.55:.9}
                                Image {
                                    anchors.fill:parent;asynchronous:true;mipmap:true;clip:true
                                    source:shelves.app.localUrl(tile.sheets[parent.at]);sourceSize.width:480;fillMode:Image.PreserveAspectCrop
                                }
                            }
                        }
                    }
                    Text {
                        visible:!!tile.choice.pick;x:9;y:6;text:"★";color:"#ffd76a";style:Text.Outline;styleColor:"#b0000000"
                        font.pixelSize:17
                    }
                    Rectangle {
                        visible:!!tile.choice.opt_in;x:7;y:7;radius:4;color:"#ed0a1627";width:52;height:20
                        Label {anchors.centerIn:parent;text:"Opt-in";color:"#ffd09b";font.pixelSize:12}
                    }
                    Rectangle {
                        visible:tile.kept;anchors {right:parent.right;top:parent.top;margins:8}
                        width:24;height:24;radius:12;color:"#63f6f5"
                        Label {anchors.centerIn:parent;text:"✓";font.pixelSize:15;font.weight:Font.Bold;color:"#091924"}
                    }
                    Label {
                        x:9;y:tile.height-26;height:24;width:parent.width-18
                        text:tile.choice.label||"";font.pixelSize:shelves.compact?13:14;font.weight:Font.DemiBold;fontSizeMode:Text.FixedSize
                        color:tile.lit?"#63f6f5":"#ecf8ff"
                    }
                    Rectangle {
                        visible:tile.sheets.length>1;x:8;y:tile.height-52;width:count.implicitWidth+14;height:20;radius:5;color:"#d9091422"
                        Label {id:count;anchors.centerIn:parent;text:(tile.choice.files?.length||0)+" panels";font.pixelSize:12;font.weight:Font.DemiBold;color:"#d5e9f3"}
                    }
                    Rectangle {visible:tile.lit||tile.ringed;anchors.fill:parent;radius:7;color:"transparent";border.width:2;border.color:tile.ringed?"white":"#63f6f5"}
                }
            }
        }
        Component {
            id:another
            C.AbstractButton {
                id:more
                hoverEnabled:true;activeFocusOnTab:true;enabled:!shelves.editor.blocked
                Accessible.name:"Add a folder"
                Keys.onReturnPressed:click()
                onClicked:folderPicker.createObject(shelves).open()
                background:Rectangle {
                    radius:7;color:more.hovered?"#203249":"#0d1b2b";border.width:more.visualFocus?2:1;border.color:more.visualFocus?"white":more.hovered?"#779bb0":"#344960"
                }
                contentItem:Item {
                    Label {anchors.centerIn:parent;anchors.verticalCenterOffset:-13;text:"+";font.pixelSize:34;color:"#63f6f5"}
                    Label {width:parent.width;y:more.height/2+12;height:24;horizontalAlignment:Text.AlignHCenter;text:"Add a folder";font.pixelSize:14;font.weight:Font.DemiBold}
                }
            }
        }
    }
    Component {
        id:folderPicker
        Dialogs.FolderDialog {
            id:dialog
            title:"Add a folder of pictures"
            onAccepted:{
                shelves.app.write("set",decodeURIComponent(selectedFolder.toString().replace(/^file:\/\//,"")),false,false,shelves.app.page,shelves.option("wallpaper.add_folder"))
                dialog.destroy()
            }
            onRejected:dialog.destroy()
        }
    }
    // Over the shelf it names. The next label pushes it out.
    Item {
        visible:!!shelves.above&&view.contentY>0
        y:view.y;width:parent.width-9;height:shelves.labelHeight;clip:true
        Rectangle {
            y:Math.min(0,shelves.next?shelves.next.y-view.contentY-height:0);width:parent.width;height:parent.height;color:"#081322"
            Caps {height:parent.height;text:shelves.above?.title||""}
        }
    }
    Rectangle {
        visible:!view.atYEnd;y:parent.height-height;width:view.width-9;height:22
        gradient:Gradient {GradientStop {position:0;color:"#00081322"} GradientStop {position:1;color:"#081322"}}
    }
}
