import QtQuick
import "../Nav.js" as Nav
import "../Groups.js" as Groups
import "../StudioRoutes.js" as Routes

// Every setting of the open page. One click moves the editor to another one.
// Where a pick decides which settings count, that pick's own lead and the others wait in one group at the end.
Item {
    id:list
    required property var host
    required property var rows
    readonly property var app:host.studio
    readonly property var page:app.page
    readonly property bool strip:!host.listBeside
    readonly property bool arcade:page.id==="arcade"
    readonly property var audio:{
        app.revision
        return arcade?Routes.arcadeAudio(page):null
    }
    readonly property string here:Routes.optionId(page,app.option)
    readonly property var row:rows.find(r=>r.id===here)
    // The group of things that are not picked: "" is closed, "open" shows its lines, a thing's id shows its settings.
    property string opened:""
    // Before the owner has answered, nobody knows which thing is picked.
    readonly property bool asking:!!page.facts_pending&&rows.some(r=>r.belongs)
    // Only its name: the setting itself is a new object at each step of a drag.
    readonly property string inHand:app.option.key||""
    readonly property var shape:{
        app.revision
        const all=Groups.arrange(page,rows,opened,inHand)
        return asking?{pinned:all.pinned,lead:null,waiting:[],entries:all.pinned.length?[]:all.entries.filter(e=>e.kind==="row"||e.kind==="title")}:all
    }
    readonly property bool grouped:!!shape.lead||shape.waiting.length>0
    readonly property bool parted:strip&&shape.pinned.length>0
    readonly property string leadId:shape.lead?.id||""
    // The strip shows one thing at a time under the settings that always count.
    readonly property var chosen:shape.waiting.find(t=>t.id===opened)||null
    readonly property var line:{
        const back={kind:"back",id:"back"}
        if(chosen)return [back,{kind:"band",id:"band:"+chosen.id,thing:chosen},...Groups.lines(chosen)]
        if(opened&&shape.direct)return [back,...Groups.lines(shape.waiting[0])]
        if(opened)return [back,...shape.waiting.map(t=>({kind:"thing",id:"thing:"+t.id,thing:t}))]
        return shape.entries.filter(e=>["band","row","part"].includes(e.kind)||e.kind==="rest"&&!parted)
    }
    readonly property var entries:strip?line:shape.entries
    // Saves replace the rows. Keep the same delegates, and the place in the list.
    readonly property int count:entries.length
    function follow(){
        const at=entries.findIndex(e=>e.kind==="row"&&e.row.id===here)
        if(at>=0){
            view.positionViewAtIndex(at,arcade&&strip?ListView.Center:ListView.Contain)
            // The list fades out at its lower end; a picked line stands clear of that.
            const line=strip?null:view.itemAtIndex(at)
            if(line)view.contentY=Math.max(view.contentY,Math.min(line.y+line.height+26-view.height,view.originY+view.contentHeight-view.height))
        }
        // A setting that always counts stays above, so the picked thing starts at the top.
        else if(shape.pinned.length&&!opened)view.positionViewAtBeginning()
    }
    function settle(){
        const belongs=row?.belongs
        opened=belongs&&!belongs.counts&&!asking?belongs.id:""
        Qt.callLater(follow)
    }
    function toggle(id){
        opened=opened===id?(id==="open"?"":"open"):id
        if(!strip&&opened)Qt.callLater(()=>{
            const at=entries.findIndex(e=>e.id===(opened==="open"?"rest":"thing:"+opened))
            if(at>=0)view.positionViewAtIndex(at,ListView.Beginning)
        })
        else Qt.callLater(()=>view.positionViewAtBeginning())
    }
    // Arrow keys go from line to line, past headings.
    function step(at,by){
        for(let i=at+by;i>=0&&i<count;i+=by)if(["row","rest","thing","back"].includes(entries[i].kind)){
            view.positionViewAtIndex(i,ListView.Contain)
            view.itemAtIndex(i)?.face.forceActiveFocus(Qt.TabFocusReason)
            return true
        }
        return false
    }
    function shift(by){view.contentX=Math.max(view.originX,Math.min(view.originX+Math.max(0,view.contentWidth-view.width),view.contentX+by))}
    onHereChanged:Qt.callLater(settle)
    onAskingChanged:Qt.callLater(settle)
    // A new pick puts its own settings first, from the top.
    onLeadIdChanged:Qt.callLater(()=>{settle();view.positionViewAtBeginning()})
    onCountChanged:if(!opened)Qt.callLater(follow)
    onStripChanged:Qt.callLater(follow)
    onWidthChanged:if(arcade&&strip)Qt.callLater(follow)

    component Entry:Item {
        id:entry
        required property var modelData
        property int at:-1
        property alias face:face
        readonly property var it:modelData||({kind:"",row:{page:{},setting:{}}})
        readonly property string kind:it.kind
        readonly property bool wide:!list.strip
        readonly property string tint:it.color||it.thing?.color||(it.inside||["part","band"].includes(kind)?"#7fc4dd":"")
        readonly property var row:it.row||({page:{},setting:{}})
        readonly property bool inside:!!it.inside&&wide
        readonly property string saved:{
            list.app.revision
            list.app.moves
            const setting=row.setting
            if(kind!=="row"||!setting.key)return ""
            if(list.arcade){
                const audio=list.audio
                if(setting.key==="arcade.sound"&&audio?.mixed)return "Mixed"
                if(setting.key==="arcade.numbers"&&["on","off"].includes(setting.current))
                    return setting.current==="on"?"On":"Off"
                if(setting.key==="arcade.cartridges.volume"&&audio&&(!audio.cartridges||audio.volume.current===0))
                    return audio.volume.current+" · Muted"
                if(setting.key==="arcade.cartridges.sound"&&audio?.cartridges&&audio.volume.current===0)
                    return "On · Volume 0"
            }
            return Nav.currentLabel(setting)
        }
        width:wide?list.width:face.width
        height:!wide?36:({title:33,part:28,band:48,rest:47,thing:35})[kind]||face.height
        // One line of the thing's color ties its rows to its heading.
        Rectangle {visible:entry.inside||entry.kind==="part"&&entry.wide;x:3;y:-4;width:2;height:parent.height+4;color:Qt.alpha(entry.tint||"#5ee4ef",.55)}
        Label {
            visible:entry.kind==="title"&&entry.wide;x:10;width:parent.width-x;height:parent.height;verticalAlignment:Text.AlignBottom;bottomPadding:5
            text:entry.it.text||"";font.pixelSize:13;font.weight:Font.Bold;color:"#8fb4c6"
        }
        Label {
            id:part
            visible:entry.kind==="part";x:entry.wide?14:0;width:entry.wide?parent.width-x:implicitWidth;height:parent.height
            verticalAlignment:entry.wide?Text.AlignBottom:Text.AlignVCenter;bottomPadding:entry.wide?4:0
            text:entry.it.text||"";font.pixelSize:13;font.weight:Font.Bold;color:entry.tint||"#8fb4c6"
        }
        Loader {
            id:heading;active:entry.kind==="band";y:entry.wide?6:0;width:entry.wide?parent.width:implicitWidth;height:entry.wide?38:36
            sourceComponent:Band {thing:entry.it.thing||null}
        }
        Chip {
            id:face
            visible:["row","rest","thing","back"].includes(entry.kind)
            readonly property bool named:entry.kind==="row"
            readonly property bool one:entry.inside||!saved.visible
            x:entry.inside?10:0;y:entry.kind==="rest"&&entry.wide?10:0
            quiet:entry.wide
            width:entry.wide?parent.width-x:entry.kind==="part"?part.implicitWidth:entry.kind==="band"?heading.implicitWidth
                :list.arcade?(view.width-2*view.spacing)/3:Math.min(220,Math.ceil(name.implicitWidth)+(glyph.visible?25:0)+28)
            height:entry.wide?(entry.kind==="rest"?37:entry.kind==="thing"?35:entry.inside?32:entry.saved?46:36):36
            accent:entry.tint||"#63f6f5"
            picked:named&&entry.row.id===list.here
            Accessible.name:named?(entry.row.setting.label||"")+(entry.saved?", "+entry.saved:"")
                :entry.kind==="back"?"Back":entry.kind==="rest"?entry.it.text:(entry.it.thing?.name||"")+", "+(entry.it.thing?.rows.length||0)+" settings"
            enabled:!list.host.writing
            opacity:1
            onActiveFocusChanged:if(ringed&&entry.at>=0)view.positionViewAtIndex(entry.at,ListView.Contain)
            Keys.onPressed:e=>{
                const by=e.key===(entry.wide?Qt.Key_Up:Qt.Key_Left)?-1:e.key===(entry.wide?Qt.Key_Down:Qt.Key_Right)?1:0
                if(by&&entry.at>=0)e.accepted=list.step(entry.at,by)
            }
            contentItem:Item {
                Loader {
                    id:glyph;visible:active;active:entry.kind==="thing"&&!!entry.it.thing?.mark
                    x:entry.wide?2:0;width:28;height:28;anchors.verticalCenter:parent.verticalCenter
                    sourceComponent:Mark {halo:false;name:entry.it.thing?.mark||"";tint:entry.tint}
                }
                Label {
                    id:name;x:glyph.visible?glyph.x+31:entry.kind==="rest"?4:5
                    width:parent.width-x-(entry.inside?(colors.visible?colors.width:value.width)+8:entry.wide&&more.visible?more.width+5:5)
                    height:!entry.inside&&entry.saved&&entry.wide?20:parent.height
                    text:face.named?entry.row.setting.short_label||entry.row.setting.label||""
                        :entry.kind==="back"?"‹":entry.kind==="rest"?entry.it.text:entry.it.thing?.name||""
                    font.pixelSize:entry.inside?13:14;font.weight:Font.DemiBold
                    color:face.picked?face.accent:entry.kind==="rest"?"#b9d0de":"#e2eef8"
                }
                Label {
                    visible:face.named&&entry.wide&&!entry.inside&&!!entry.saved;x:5;y:19;width:parent.width-10;height:17
                    text:entry.saved;font.pixelSize:12;color:"#96b5c6"
                }
                Row {
                    id:colors;readonly property var held:{list.app.revision;list.app.moves;return entry.inside?Nav.dots(entry.row.setting).slice(0,8):[]}
                    visible:held.length>0;anchors.right:parent.right;anchors.rightMargin:3;anchors.verticalCenter:parent.verticalCenter;spacing:3
                    Repeater {
                        model:colors.held
                        Rectangle {required property string modelData;width:11;height:11;radius:6;color:modelData;border.width:1;border.color:"#40ffffff"}
                    }
                }
                Label {
                    id:value;visible:entry.inside&&!colors.visible;anchors.right:parent.right;anchors.rightMargin:3;height:parent.height
                    // At least its share, and all the room a short name leaves.
                    width:Math.min(implicitWidth,Math.max(parent.width*.45,parent.width-name.x-name.implicitWidth-11));horizontalAlignment:Text.AlignRight
                    text:entry.saved;font.pixelSize:12;color:face.picked?face.accent:"#9dbbcb";fontSizeMode:Text.FixedSize
                }
                Row {
                    id:more;visible:entry.wide&&["rest","thing"].includes(entry.kind);anchors.right:parent.right;height:parent.height;spacing:1
                    // The whole wardrobe, small, while it is closed. A list for a Repeater is copied whole, and a thing
                    // carries its rows and their page, so it gets just the symbols.
                    Repeater {
                        model:entry.kind==="rest"&&!entry.it.open?entry.it.things.filter(t=>t.mark).map(t=>({mark:t.mark,color:t.color})):[]
                        Mark {required property var modelData;name:modelData.mark;tint:modelData.color;halo:false;width:15;height:15;anchors.verticalCenter:parent.verticalCenter;opacity:.85}
                    }
                    Label {visible:entry.kind==="thing";text:entry.it.thing?.rows.length||"";height:parent.height;font.pixelSize:12;color:"#86a5b6";rightPadding:3}
                    Text {
                        Accessible.ignored:true
                        width:17;height:parent.height;verticalAlignment:Text.AlignVCenter;horizontalAlignment:Text.AlignRight
                        font.family:"Symbols Nerd Font Mono";font.pixelSize:17;color:"#9dbbcb"
                        text:String.fromCodePoint(entry.it.open?0xf0140:0xf0142)
                    }
                }
            }
            onClicked:{
                if(named)list.host.open(Object.assign({},entry.row,{choice:null}))
                else if(entry.kind==="back")list.toggle(list.chosen?"open":list.opened)
                else if(entry.kind==="rest")list.opened=list.opened?"":"open"
                else list.toggle(entry.it.thing.id)
            }
        }
    }
    // The picked thing's own heading: its symbol, its color, its name.
    component Band:Rectangle {
        id:band
        property var thing
        readonly property color tint:thing?.color||"#5ee4ef"
        implicitWidth:Math.ceil(title.implicitWidth)+title.x+10;radius:8
        gradient:Gradient {
            orientation:Gradient.Horizontal
            GradientStop {position:0;color:Qt.alpha(band.tint,.30)}
            GradientStop {position:1;color:Qt.alpha(band.tint,.05)}
        }
        Mark {id:symbol;visible:!!band.thing?.mark;x:3;width:34;height:34;anchors.verticalCenter:parent.verticalCenter;name:band.thing?.mark||"";tint:band.thing?.color||""}
        Label {
            id:title;x:band.thing?.mark?40:11;width:band.width-x-6;height:parent.height;text:band.thing?.name||""
            font.pixelSize:17;font.weight:Font.Bold;color:Qt.lighter(band.tint,1.12)
        }
    }

    // Settings that always count. They stay put while the rest scrolls.
    Column {
        id:top;visible:!list.strip&&list.shape.pinned.length>0;width:parent.width;spacing:3
        Repeater {
            model:top.visible?list.shape.pinned.length:0
            Entry {modelData:({kind:"row",id:"",row:list.shape.pinned[index]||{page:{},setting:{}},color:""});required property int index}
        }
    }
    Row {
        id:head;visible:list.parted;height:36;width:parent.width;spacing:6
        Repeater {
            model:list.parted?list.shape.pinned.length:0
            Entry {required property int index;modelData:({kind:"row",id:"",row:list.shape.pinned[index]||{page:{},setting:{}},color:""})}
        }
        Chip {
            visible:list.shape.waiting.length>0;height:36;quiet:true;text:(list.page.others||"Not in use now")+(list.opened?"  ▴":"  ▾")
            picked:!!list.opened;onClicked:list.opened=list.opened?"":"open"
        }
    }
    ListView {
        id:view
        y:list.strip?(list.parted?42:0):top.visible?top.height+4:0
        width:parent.width;height:list.strip?36:parent.height-y
        orientation:list.strip?ListView.Horizontal:ListView.Vertical
        spacing:list.strip?6:3;clip:true;boundsBehavior:Flickable.StopAtBounds
        snapMode:list.arcade&&list.strip?ListView.SnapToItem:ListView.NoSnap
        cacheBuffer:3000
        model:list.visible?list.count:0
        delegate:Entry {required property int index;at:index;modelData:list.entries[index]||({kind:"",row:{page:{},setting:{}}})}
        // A wheel turns the strip sideways.
        WheelHandler {
            enabled:list.strip;acceptedDevices:PointerDevice.Mouse|PointerDevice.TouchPad
            onWheel:e=>{
                const turned=e.angleDelta.x||e.angleDelta.y
                list.shift(-(turned%120?e.pixelDelta.x||e.pixelDelta.y||turned:turned))
            }
        }
    }
    // More past either end of the strip, and below the list.
    component More:Rectangle {
        id:more
        property bool back:false
        visible:list.strip&&(back?!view.atXBeginning:!view.atXEnd)
        Accessible.ignored:true // for the mouse; Tab and the arrows reach every setting
        x:back?0:parent.width-width;y:view.y;width:44;height:36
        gradient:Gradient {
            orientation:Gradient.Horizontal
            GradientStop {position:more.back?1:0;color:"#000d1c2c"}
            GradientStop {position:more.back?.45:.55;color:"#0d1c2c"}
        }
        Text {
            anchors.right:more.back?undefined:parent.right;anchors.left:more.back?parent.left:undefined;anchors.verticalCenter:parent.verticalCenter
            font.family:"Symbols Nerd Font Mono";font.pixelSize:20;color:"#b9d0de";text:String.fromCodePoint(more.back?0xf0141:0xf0142)
        }
        TapHandler {onTapped:list.shift((more.back?-.7:.7)*view.width)}
        HoverHandler {cursorShape:Qt.PointingHandCursor}
    }
    More {}
    More {back:true}
    Rectangle {
        visible:!list.strip&&!view.atYEnd;y:parent.height-height;width:view.width;height:26
        gradient:Gradient {GradientStop {position:0;color:"#00081322"} GradientStop {position:1;color:"#081322"}}
    }
    Rectangle {visible:!list.strip;anchors.right:parent.right;anchors.rightMargin:-8;width:1;height:parent.height;color:"#1d3145"}
}
