import QtQuick
import QtQuick.Controls
import QtQuick.Effects
import Quickshell
import Quickshell.Io
import "../adaptive" as A

// A hand only moves the gap. On release send the owner one address and its new neighbor.
Item {
    id:page
    required property var panel
    required property var viewport
    readonly property var fit:panel.fitting
    readonly property var bar:fit.bar
    readonly property var book:fit.book?.pieces||({})
    readonly property var screen:QsWindow.window?.screen??null
    readonly property color glow:"#50d8df"
    readonly property bool roomy:width>1500
    readonly property var lanes:["left","middle","right"]
    property string selected:""
    property string special:""
    property string outfit:"your bar"
    property var cuts:({})
    property color surface:"#0b0c12"
    property var states:({})
    readonly property var missing:{
        const names=all.filter(p=>states[idOf(p)]==="hidden").map(p=>p.title)
        return Array.from(new Set(names)).map(title=>{
            const count=names.filter(name=>name===title).length
            return count>1?title+" × "+count:title
        })
    }
    readonly property var compact:all.filter(p=>states[idOf(p)]==="short").map(p=>p.title)
    property bool allPieces:false
    property bool savedBars:false
    property bool usingPad:false
    readonly property var current:all.find(p=>idOf(p)===selected)
    readonly property string section:special||(current?(book[current.piece]?.reads?"meters":current.piece):"")
    readonly property var all:lanes.reduce((a,k)=>a.concat(bar?.lanes[k]||[]),[])
    readonly property var here:all.map(p=>p.piece)
    readonly property var silent:["camera","usage","tray","song","spectrum","update","workspaces"]
    readonly property var rows:lanes.map(k=>(bar?.lanes[k]||[]).filter(p=>!silent.includes(p.piece)||["shown","short","hidden"].includes(states[idOf(p)])||allPieces||selected===idOf(p)))
    readonly property var spare:["weather","song","title","spectrum","processor","graphics","power","disk","summary","tray"]
    readonly property var additions:(allPieces?Object.keys(book):spare).filter(k=>k!=="space"&&(k!=="power"||bar?.watts)
        &&(k!=="battery"||bar?.battery)&&(!here.includes(k)||!!book[k]?.reads||(!allPieces&&silent.includes(k)&&!["shown","short","hidden"].includes(states[k+0]))))
    readonly property var looks:Object.entries(book[current?.piece]?.looks||{}).filter(pair=>!book[current?.piece]?.setting)
    readonly property var sets:["four-questions","horizon","wings","twin-dials","headline","mine","spine","labels-right"]
    readonly property var samples:({weather:"☁  7°",song:"♪  Song title",title:"Firefox",spectrum:"▂▅▇▄▂",tray:"▾",usage:"▰▰▱",update:"↑",camera:"◉"})
    property string addLane:""
    readonly property bool listening:visible&&!!fit.helper&&Window.active
    onListeningChanged:if(fit?.helper&&fit.owner==="topshelf")fit.send({pad:listening})
    property string focusId:""
    property int focusRow:0
    property var hand:null
    property bool dragging:false
    // A lifted piece floats between its seat (0) and the hand (1). After a drop it settles while the bar takes the change.
    property bool settling:false
    property bool taken:false
    readonly property bool open:dragging||settling
    readonly property bool still:panel.app.calm
    property real lift:0
    property point seat
    property point grip
    property point start
    property point cursor
    property int target:-1
    property int slot:0
    property string pointing:""
    property bool preview:false
    implicitHeight:body.height
    function idOf(p){return p.piece+(p.number||0)}
    function address(p){return p?{piece:p.piece,number:p.number||0}:null}
    // Looks with a picture of their own, cut from the real bar at three times its size.
    readonly property var drawn:({
        internet:["house","matching-pill","two-numbers","mirror","blocks","one-number","rings","wakes-up","horizon","wings","twin-dials","tower","labels-right","hud","arcade"],
        load:["four-questions","horizon","wings","twin-dials","spine","labels-right"],
        processor:["labels-right","hud","arcade","tower"],graphics:["labels-right","hud","arcade","tower"],
        heat:["horizon","labels-right","hud","arcade"],
        memory:["wings","twin-dials","spine","tower","labels-right","hud","arcade"],
        power:["spine","tower","labels-right","hud","arcade"]})
    readonly property var plain:["search","shelf","clock","workspaces","notices","network","bluetooth","microphone","battery","heat","memory","sound",
        "power-button","processor","graphics","power","disk","summary"]
    function art(piece,look=""){
        const own=look||({internet:"house",load:"four-questions"})[piece]
        const name=drawn[piece]?.includes(own)?piece+"-"+own:plain.includes(piece)?piece:""
        return name?Qt.resolvedUrl("pieces/"+name+".png"):""
    }
    function lookArt(piece,look){
        if(!drawn[piece]?.includes(look)){
            if(["labels-right","spine"].includes(look))return frame("meter_layout",look)
            if(["hud","arcade"].includes(look))return frame("profile",look)
        }
        return art(piece,look)
    }
    function frame(key,value){
        const option=panel.fields[key]?.choices?.find(c=>c.value===value),p=option?.preview
        return panel.app.localUrl(p?.tile||p?.idle||p?.image)
    }
    // Asleep, this look is a small globe. While it is picked, show what the look is for.
    function asleep(part,cut){return part.piece==="internet"&&part.look==="wakes-up"&&!!cut&&cut.width<40}
    readonly property bool shelfVisible:visible&&viewport.contentY<=rack.height
    function snap(){
        if(!shelfVisible||!fit.live||!screen||hand||!bar||QsWindow.window?.height>=screen.height-20)return
        const s=screen
        fit.ask({strip:{name:s.name,x:s.x,y:s.y,width:s.width,height:s.height}},reply=>{
            if(!reply.cuts||hand)return
            surface=reply.surface||"#0b0c12"
            cuts=reply.cuts
            states=reply.states||({})
        })
    }
    Timer {id:refresh;interval:340;onTriggered:page.snap()}
    onScreenChanged:{
        surface="#0b0c12"
        cuts=states=({})
        if(fit?.helper&&screen)fit.send({hello:screen.name})
        refresh.restart()
    }
    onBarChanged:refresh.restart()
    onShelfVisibleChanged:if(shelfVisible)refresh.restart()
    Connections {
        target:page.fit
        function onDid(line){if(!line.copies&&!line.strip&&!line.play&&line.pad===undefined)refresh.restart()}
        function onController(button,held){if(page.listening)page.pad(button,held)}
    }
    function home(){
        viewport.contentY=0
        special=selected=addLane=""
        savedBars=allPieces=false
    }
    function act(request,done){
        cancelPeek(false)
        fit.piece(request,reply=>{
            if(request.op==="look")outfit=book[request.piece].title+": "+book[request.piece].looks[request.look]
            else outfit="your bar"
            if(done)done(reply)
        })
    }
    function choose(p){
        cancelPeek(true)
        const id=idOf(p),was=selected
        home()
        selected=was===id?"":id
        focusId=id
    }
    function reveal(ref,focus){
        if(!bar)return false
        if(ref.startsWith("@piece:")){
            home()
            const kind=ref.slice(7),p=all.find(p=>p.piece===kind)
            if(p){
                selected=idOf(p)
                const lane=lanes.indexOf(p.lane)
                if(focus)walk(lane,rows[lane].findIndex(item=>idOf(item)===selected))
            }else{
                allPieces=true
                Qt.callLater(()=>extras.itemAt(additions.indexOf(kind))?.forceActiveFocus(Qt.TabFocusReason))
            }
            return true
        }
        if(ref==="meter_layout"||ref==="profile"){
            home()
            const tile=(ref==="profile"?profiles:starts).itemAt(0)
            if(!tile)return false
            Qt.callLater(()=>{panel.show(tile);if(focus)tile.forceActiveFocus(Qt.TabFocusReason)})
            return true
        }
        const group=panel.layout.groups.find(g=>g.controls.includes(ref))
        if(!group?.piece)return false
        if(section!==group.piece){
            home()
            const piece=all.find(p=>group.piece==="meters"?book[p.piece]?.reads:p.piece===group.piece)
            if(piece)selected=idOf(piece)
            else special=group.piece
            Qt.callLater(()=>panel.reveal(ref,focus))
            return true
        }
        return false
    }
    function more(lane){
        home()
        allPieces=true
        addLane=lane
        Qt.callLater(()=>extras.itemAt(0)?.forceActiveFocus(Qt.TabFocusReason))
    }
    function saveAs(){nameField.text="";savePopup.open()}
    function saved(){
        savedBars=!savedBars
        if(savedBars){
            savedRow.forceLayout()
            starters.forceLayout()
            body.forceLayout()
            panel.show(savedRow)
            const first=names.itemAt(0)||newBar
            first.forceActiveFocus(Qt.TabFocusReason)
        }
    }
    function add(piece,lane,before,done){
        const request=here.includes(piece)&&!book[piece].reads?{op:"move",piece}:{op:"add",piece}
        if(lane){request.lane=lane;request.before=address(before)}
        else if(request.op==="move"){selected=piece+0;return}
        const at=before?all.indexOf(before):all.findIndex(p=>lanes.indexOf(p.lane)>lanes.indexOf(lane))
        const n=all.slice(0,at<0||!lane?all.length:at).filter(p=>p.piece===piece).length
        act(request,()=>{if(done)done();home();selected=piece+(book[piece].reads?n:0)})
    }
    function remove(p){
        if(!p)return
        act(Object.assign(address(p),{op:"remove"}),()=>home())
    }
    function startHand(item,x,y,p,fresh){
        cancel()
        start=item.mapToItem(page,x,y)
        seat=item.mapToItem(page,item.width/2,fresh?item.height/2-14:item.height/2)
        // Held where it was grabbed, and high enough that the open place shows under it.
        grip=Qt.point(fresh?0:seat.x-start.x,-30)
        hand={piece:p.piece,part:p,fresh:fresh,width:item.width}
    }
    function moveHand(item,x,y){
        if(!hand)return
        cursor=item.mapToItem(page,x,y)
        if(!dragging&&Math.abs(cursor.x-start.x)+Math.abs(cursor.y-start.y)<6)return
        if(!dragging){
            dragging=true
            drift.to=1
            drift.restart()
        }
        if(viewport.contentY>0&&cursor.y<viewport.contentY+48)viewport.contentY=0
        target=cursor.y<0||cursor.y>rack.height?-1:Math.min(2,Math.max(0,Math.floor((cursor.y-4)/57)))
        if(target>=0)slot=rowItems.itemAt(target).gapAt(cursor.x)
    }
    function release(){
        const h=hand
        if(!h||settling)return
        if(!dragging){hand=null;h.fresh?add(h.piece,addLane):choose(h.part);return}
        if(target<0){
            const off=!h.fresh&&cursor.y>rack.height
            cancel()
            if(off)remove(h.part)
            return
        }
        const before=rows[target].filter(p=>h.fresh||idOf(p)!==idOf(h.part))[slot]
        taken=!h.fresh&&h.part.lane===lanes[target]&&rows[target].indexOf(h.part)===slot
        seat=rowItems.itemAt(target).place()
        settling=true
        dragging=false
        drift.to=0
        drift.restart()
        if(taken)return
        give.restart()
        const done=()=>{if(hand===h){taken=true;h.fresh?cancel():settle()}}
        if(h.fresh)add(h.piece,lanes[target],before,done)
        else act(Object.assign(address(h.part),{op:"move",lane:lanes[target],before:address(before)}),done)
    }
    function settle(){if(settling&&taken&&!drift.running)cancel()}
    function cancel(){give.stop();drift.stop();dragging=settling=false;lift=0;hand=null}
    NumberAnimation {id:drift;target:page;property:"lift";duration:page.still?0:drift.to?120:170;easing.type:Easing.OutCubic;onStopped:Qt.callLater(page.settle)}
    // A change the bar would not take leaves the piece where it was.
    Timer {id:give;interval:1200;onTriggered:page.cancel()}
    function cancelPeek(restore){
        pause.stop()
        pointing=""
        if(restore&&preview)fit.ask({peek:null})
        preview=false
    }
    function point(look,on){
        if(on){pointing=look;pause.restart()}
        else if(pointing===look)cancelPeek(true)
    }
    Timer {
        id:pause;interval:175
        onTriggered:{
            if(!page.current||!page.pointing||!page.fit.live||page.pointing===page.current.look)return
            page.preview=true
            page.actPeek(page.pointing)
        }
    }
    function actPeek(look){fit.piece(Object.assign(address(current),{op:"look",look:look,peek:true}))}
    function movePart(p,dx,dy){
        if(!p)return
        const from=lanes.indexOf(p.lane),to=from+dy
        if(to<0||to>2)return
        const i=rows[from].findIndex(q=>idOf(q)===idOf(p)),dest=rows[to].filter(q=>idOf(q)!==idOf(p))
        const pos=dy?Math.min(i,dest.length):i+dx
        if(pos<0||pos>dest.length)return
        act(Object.assign(address(p),{op:"move",lane:lanes[to],before:address(dest[pos])}),()=>walk(to,pos))
    }
    function walk(row,i){
        focusRow=row
        const at=Math.min(rows[row].length,Math.max(0,i))
        focusId=rows[row][at]?idOf(rows[row][at]):""
        rowItems.itemAt(row)?.focusAt(at)
        viewport.contentY=0
    }
    function pad(button,held){
        usingPad=true
        const focus=page.Window.activeFocusItem
        if(savePopup.visible){
            if(button==="b")savePopup.close()
            else if(button==="a"&&save.enabled)save.click()
            else if(button==="x"||button==="left")nameField.text=nameField.text.slice(0,-1)
            else if(button==="right"&&nameField.length<40)nameField.text+="a"
            else if(button==="up"||button==="down"){
                const alphabet=" abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"
                const i=alphabet.indexOf(nameField.text.slice(-1))
                nameField.text=nameField.text.slice(0,-1)+alphabet[(Math.max(i,0)+(button==="up"?1:-1)+alphabet.length)%alphabet.length]
            }
            return
        }
        if(panel.popupButton(button))return
        if(button==="y"){panel.undo();return}
        if(button==="b"){
            if(section||allPieces){home();walk(0,0)}
            else panel.host?.back()
            return
        }
        if(button==="x"){remove(rack.activeFocus?all.find(a=>idOf(a)===focusId):current);return}
        if(button==="a"&&focus?.click){focus.click();return}
        const arrows={left:Qt.Key_Left,right:Qt.Key_Right,up:Qt.Key_Up,down:Qt.Key_Down,a:Qt.Key_Return}
        if(!rack.activeFocus&&(!focus||focus===panel||!panel.activeFocus)){walk(0,0);return}
        if(rack.activeFocus){
            if(button==="a"&&current&&focusId===selected){(lookItems.itemAt(0)||moves).forceActiveFocus(Qt.TabFocusReason);return}
            key(arrows[button],held?Qt.ShiftModifier:0)
            return
        }
        const forward=button==="right"||button==="down"
        if(focus instanceof Slider&&["right","left"].includes(button)){
            forward?focus.increase():focus.decrease()
            focus.moved()
        }else if(focus?.step&&["left","right"].includes(button))focus.step(forward?1:-1)
        else if(focus?.nextItemInFocusChain)focus.nextItemInFocusChain(forward)?.forceActiveFocus(Qt.TabFocusReason)
    }
    function key(k,mods){
        const dir=[Qt.Key_Left,Qt.Key_Right,Qt.Key_Up,Qt.Key_Down].indexOf(k)
        if(dir<0&&k!==Qt.Key_Delete&&k!==Qt.Key_Return&&k!==Qt.Key_Enter)return false
        if(!rack.activeFocus&&!panel.activeFocus)return false
        const p=all.find(a=>idOf(a)===focusId)
        if(!rack.activeFocus&&page.Window.activeFocusItem!==panel)return false
        if(k===Qt.Key_Delete)remove(p)
        else if(dir<0){
            if(p)choose(p)
            else if(rack.activeFocus)more(lanes[focusRow])
            else walk(0,0)
        }
        else {
            const dx=[-1,1,0,0][dir],dy=[0,0,-1,1][dir]
            const i=p?rows[focusRow].findIndex(q=>idOf(q)===focusId):0
            if((mods&Qt.ShiftModifier)&&p)movePart(p,dx,dy)
            else if(rack.activeFocus&&focusRow+dy<0)panel.headerFocus()
            else if(focusRow+dy>2)(current?(lookItems.itemAt(0)||moves):extras.itemAt(0))?.forceActiveFocus(Qt.TabFocusReason)
            else walk(Math.max(0,focusRow+dy),p?i+dx:0)
        }
        return true
    }

    component Heading: Item {
        property string text
        property string more:""
        height:24;width:parent.width
        A.Label {id:h;height:24;text:parent.text;font.pixelSize:17;font.weight:Font.Bold;color:"#f4fbff"}
        A.Label {id:m;x:h.implicitWidth+12;height:24;width:Math.min(implicitWidth,parent.width-x-4);text:parent.more;font.pixelSize:13;color:"#a9c6d6"}
        Rectangle {x:m.x+m.width+14;y:13;height:1;width:Math.max(0,parent.width-x)
            gradient:Gradient {orientation:Gradient.Horizontal
                GradientStop {position:0;color:Qt.alpha(page.glow,.55)} GradientStop {position:1;color:Qt.alpha(page.glow,0)}}}
    }
    component Face: Item {
        id:face
        required property var part
        property bool awake:false
        readonly property var live:page.cuts[page.idOf(part)]
        readonly property var cut:awake&&page.asleep(part,live)?null:live
        readonly property string sample:page.samples[part.piece]||part.title||""
        implicitWidth:cut?cut.width*1.5:picture.status===Image.Ready?picture.sourceSize.width/2:label.implicitWidth+8
        Image {
            id:picture;anchors.centerIn:parent
            source:face.cut?.image||page.art(face.part.piece,face.part.look)
            width:Math.min(parent.width,face.implicitWidth);height:Math.min(parent.height,sourceSize.height*width/Math.max(1,sourceSize.width))
            mipmap:true;fillMode:Image.PreserveAspectFit
        }
        A.Label {id:label;anchors.centerIn:parent;text:face.sample;font.pixelSize:14;visible:picture.status!==Image.Ready}
    }
    component Handle: MouseArea {
        id:handle
        required property var part
        property bool fresh:false
        preventStealing:true;hoverEnabled:true;cursorShape:pressed?Qt.ClosedHandCursor:Qt.OpenHandCursor
        onPressed:m=>page.startHand(parent,m.x,m.y,part,fresh)
        onPositionChanged:m=>{if(pressed)page.moveHand(parent,m.x,m.y)}
        onReleased:page.release()
        onCanceled:page.cancel()
    }
    component Card: AbstractButton {
        id:tile
        property url art:""
        property string sample:""
        property bool chosen:false
        property bool check:false
        property real zoom:1.2
        hoverEnabled:true;activeFocusOnTab:true
        height:74;padding:0
        Accessible.name:text
        onActiveFocusChanged:if(activeFocus)page.panel.show(tile)
        Keys.onReturnPressed:click()
        background:Rectangle {
            radius:9;color:tile.chosen?"#18334a":"#101f33"
            border.width:tile.chosen||tile.visualFocus?2:1
            border.color:tile.visualFocus?"white":tile.chosen?page.glow:tile.hovered?"#779bb0":"#22374c"
        }
        contentItem:Item {
            Rectangle {
                x:4;y:4;width:parent.width-8;height:parent.height-32;radius:6;color:"#0b0c12"
                Image {id:im;anchors.centerIn:parent;source:tile.art
                    width:Math.min(parent.width-10,sourceSize.width/3*tile.zoom);height:parent.height-1
                    fillMode:Image.PreserveAspectFit;mipmap:true}
                A.Label {anchors.centerIn:parent;visible:im.status!==Image.Ready;text:tile.sample;width:parent.width-8
                    horizontalAlignment:Text.AlignHCenter;font.pixelSize:15;color:"#cfe3f2"}
            }
            A.Label {x:6;y:parent.height-28;width:parent.width-12;height:26;horizontalAlignment:Text.AlignHCenter
                text:tile.text;font.pixelSize:14;font.weight:tile.chosen?Font.Bold:Font.DemiBold;color:tile.chosen?page.glow:"#dcebf5"}
            Rectangle {visible:tile.chosen&&tile.check;x:parent.width-25;y:8;width:18;height:18;radius:9;color:page.glow
                A.Label {anchors.centerIn:parent;text:"✓";color:"#081322";font.pixelSize:12;font.weight:Font.Bold}}
        }
    }

    Column {
        id:body;width:parent.width;spacing:10
        FocusScope {
            id:rack;width:parent.width;height:180
            Rectangle {anchors.fill:parent;radius:12;color:"#0c1a2b";border.color:"#25435a"}
            Column {
                x:12;y:7;width:parent.width-24;spacing:5
                Repeater {
                    id:rowItems;model:3
                    Item {
                        id:lane
                        required property int index
                        readonly property var parts:page.rows[index]
                        readonly property bool landing:page.open&&page.target===index
                        readonly property int skip:page.open&&!page.hand?.fresh?parts.findIndex(p=>page.idOf(p)===page.idOf(page.hand.part)):-1
                        readonly property real space:!landing?0:page.hand?.fresh?held.implicitWidth+14:page.hand?.width||0
                        readonly property real gapX:before(page.slot+(skip>=0&&skip<page.slot?1:0))
                        readonly property real total:parts.reduce((w,p,i)=>w+(i===skip?0:(pieces.itemAt(i)?.size||0)),space)
                        readonly property real zoom:Math.min(1,(track.width-65)/Math.max(1,total))
                        readonly property real originX:index===0?10:index===1?Math.max(10,(track.width-total*zoom)/2):track.width-total*zoom-56
                        width:parent.width;height:52
                        function before(i){
                            let x=0
                            for(let j=0;j<i;j++)if(j!==skip)x+=pieces.itemAt(j)?.size||0
                            return x
                        }
                        function gapAt(x){
                            let at=0
                            const p=(x-track.mapToItem(page,0,0).x-originX)/zoom
                            for(let i=0;i<parts.length;i++){
                                if(i===skip)continue
                                const part=pieces.itemAt(i)
                                if(p<before(i)+(part?.size||0)/2)return at
                                at++
                            }
                            return at
                        }
                        function place(){return track.mapToItem(page,originX+(gapX+space/2)*zoom,26)}
                        function focusAt(i){(pieces.itemAt(i)||plus).forceActiveFocus(Qt.TabFocusReason)}
                        A.Label {width:58;height:52;text:["Left","Middle","Right"][lane.index];font.pixelSize:14;font.weight:Font.DemiBold;color:"#a9c6d6"}
                        Rectangle {
                            id:track;x:64;width:parent.width-x;height:52;radius:9;color:page.surface
                            border.color:lane.landing?page.glow:"#1b3145"
                            Item {
                                x:lane.originX;height:52;scale:lane.zoom;transformOrigin:Item.Left
                                Behavior on x {enabled:page.dragging&&!page.still;NumberAnimation {duration:160;easing.type:Easing.OutCubic}}
                                Repeater {
                                    id:pieces;model:lane.parts.length
                                    Item {
                                        id:unit
                                        required property int index
                                        readonly property var part:lane.parts[index]||({})
                                        readonly property string key:page.idOf(part)
                                        readonly property bool picked:page.selected===key
                                        readonly property bool hiddenHere:page.states[key]==="hidden"
                                        readonly property real size:face.implicitWidth+(picked?12:lane.index===2?9:14)
                                        readonly property int pos:index-(lane.skip>=0&&lane.skip<index?1:0)
                                        x:lane.before(index)+(lane.landing&&pos>=page.slot?lane.space:0)
                                        Behavior on x {enabled:page.dragging&&!page.still;NumberAnimation {duration:160;easing.type:Easing.OutCubic}}
                                        height:52;width:size;opacity:index===lane.skip?0:hiddenHere?.62:1
                                        activeFocusOnTab:true;Accessible.role:Accessible.Button;Accessible.name:part.title||""
                                        Accessible.onPressAction:page.choose(part)
                                        onActiveFocusChanged:if(activeFocus){page.focusRow=lane.index;page.focusId=key}
                                        Rectangle {
                                            anchors.fill:parent;anchors.margins:1;radius:9
                                            color:unit.picked||handle.containsMouse||unit.part.group!=null?"#1c50d8df":"transparent"
                                            border.width:2;border.color:unit.activeFocus?"white":unit.picked?page.glow:"transparent"
                                        }
                                        Face {id:face;part:unit.part;awake:unit.picked;anchors.centerIn:parent;width:implicitWidth;height:47}
                                        Handle {id:handle;part:unit.part;anchors.fill:parent}
                                        ToolTip.visible:handle.containsMouse&&!page.open;ToolTip.delay:600;ToolTip.text:(part.title||"")+(hiddenHere?" · Giving way on this screen":"")
                                    }
                                }
                                Rectangle {
                                    visible:lane.landing;x:lane.gapX+2
                                    y:2;height:48;width:lane.space-4;radius:9;color:"#1f50d8df";border.width:2;border.color:page.glow
                                    opacity:page.dragging?1:page.lift
                                    Behavior on x {enabled:page.dragging&&!page.still;NumberAnimation {duration:160;easing.type:Easing.OutCubic}}
                                }
                            }
                            A.Label {visible:!lane.parts.length&&!lane.landing;anchors.centerIn:parent;width:parent.width-86
                                text:"Nothing here. Drag a piece in, or press ＋";horizontalAlignment:Text.AlignHCenter;font.pixelSize:14;color:page.surface.hslLightness>.55?"#364e65":"#7f9bae"}
                            A.Chip {
                                id:plus;anchors.right:parent.right;anchors.rightMargin:9;anchors.verticalCenter:parent.verticalCenter
                                width:36;height:34;size:17;text:"＋";Accessible.name:"Add a piece to the "+page.lanes[lane.index]
                                onClicked:page.more(page.lanes[lane.index])
                                onActiveFocusChanged:if(activeFocus){page.focusId="";page.focusRow=lane.index}
                            }
                        }
                    }
                }
            }
        }
        A.Label {
            visible:!!text;width:parent.width;wrapMode:Text.Wrap;color:"#a9c6d6";font.pixelSize:14
            text:[page.missing.length?"Giving way on this screen: "+page.missing.join(", "):"",
                  page.compact.length?"Shown smaller on this screen: "+page.compact.join(", "):""].filter(Boolean).join("   ·   ")
        }
        A.Label {visible:!!page.fit.error;text:page.fit.error;color:"#ffac94";width:parent.width;wrapMode:Text.Wrap}
        Column {
            id:starters;visible:!page.section;width:parent.width;spacing:10
            Heading {text:"Add a piece";more:page.dragging&&!page.hand.fresh?"Drop the "+page.hand.part.title.toLowerCase()+" here to take it off the bar":"Drag it up, or press Enter"}
            Flow {
                width:parent.width;spacing:8
                Repeater {
                    id:extras;model:page.additions
                    Card {
                        required property string modelData
                        width:Math.floor((parent.width+8)/(page.roomy?10:page.width<800?3:5)-8);height:page.roomy?92:74
                        text:page.book[modelData]?.title||"";sample:page.samples[modelData]||text;art:page.art(modelData)
                        onClicked:page.add(modelData,page.addLane)
                        Handle {anchors.fill:parent;fresh:true;part:({piece:parent.modelData,title:parent.text})}
                    }
                }
            }
            Heading {text:"Start from";more:"A whole bar, or a set of meters"}
            Flow {
                width:parent.width;spacing:8
                Repeater {
                    id:starts;model:page.sets
                    Card {
                        required property string modelData
                        property bool mine:modelData==="mine"
                        width:Math.floor((parent.width+8)/(page.width<800?3:6)-8)
                        text:mine?"Your saved bars":page.fit.book?.sets[modelData]?.title||""
                        chosen:!mine&&page.bar?.preset===modelData
                        art:mine?"":modelData==="headline"?page.art("summary"):page.art("load",modelData)
                        zoom:1.1;sample:mine?(page.bar?.saved.join("   ·   ")||"Save as…"):""
                        onClicked:mine?page.saved():page.panel.set("meter_layout",modelData)
                    }
                }
                Repeater {
                    id:profiles;model:page.panel.fields.profile?.choices||[]
                    Card {
                        required property var modelData
                        width:Math.floor((parent.width+8)/(page.width<800?3:6)-8)
                        text:modelData.label;chosen:page.bar?.preset===modelData.value
                        zoom:1.1;art:Qt.resolvedUrl("pieces/bar-"+modelData.value+".png")
                        onClicked:page.act({op:"preset",name:modelData.value},()=>page.home())
                    }
                }
            }
            Flow {
                id:savedRow;visible:page.savedBars;width:parent.width;spacing:8
                Repeater {
                    id:names;model:page.bar?.saved||[]
                    A.Chip {required property string modelData;text:modelData;onClicked:page.act({op:"use",name:modelData},()=>page.home())}
                }
                A.Chip {id:newBar;text:"Save as…";onClicked:page.saveAs()}
            }
            Flow {
                width:parent.width;spacing:8
                A.Chip {text:page.allPieces?"Fewer pieces":"All pieces";onClicked:page.allPieces?page.home():page.more("")}
                A.Chip {visible:!!page.panel.fields.profile?.changed_from_default;text:"Reset bar preset";onClicked:page.panel.reset("profile")}
                A.Chip {visible:!!page.panel.fields.meter_layout?.changed_from_default;text:"Reset meter set";onClicked:page.panel.reset("meter_layout")}
            }
        }
        Row {
            visible:!!page.section;width:parent.width;spacing:18
            Column {
                width:238;spacing:9
                A.Label {height:26;width:parent.width;text:page.current?.title||page.section;font.pixelSize:21;font.weight:Font.DemiBold}
                A.Label {visible:page.current?.piece==="internet";width:parent.width;wrapMode:Text.Wrap;fontSizeMode:Text.FixedSize
                    text:"How fast things go up and down.";font.pixelSize:14;color:"#a9c6d6"}
                Row {spacing:10;visible:page.current?.piece==="internet"&&page.current?.look==="wakes-up"
                    Image {source:Qt.resolvedUrl("pieces/internet-asleep.png");height:32;width:sourceSize.width/3;fillMode:Image.PreserveAspectFit;mipmap:true;anchors.verticalCenter:parent.verticalCenter}
                    A.Label {width:195;wrapMode:Text.Wrap;fontSizeMode:Text.FixedSize;text:"On the bar, a globe until something moves.";font.pixelSize:14;color:"#a9c6d6"}}
                Row {spacing:7;visible:!!page.current
                    A.Chip {id:moves;text:"‹  Move";width:115;height:36;size:14;onClicked:page.movePart(page.current,-1,0)}
                    A.Chip {text:"Move  ›";width:115;height:36;size:14;onClicked:page.movePart(page.current,1,0)}}
                A.Chip {visible:!!page.current;text:page.current?.group!=null?"Take the pill apart":"Join the next one in a pill";width:237;height:36;size:14
                    onClicked:page.act(Object.assign(page.address(page.current),{op:page.current.group!=null?"apart":"join"}))}
                A.Chip {visible:!!page.current&&!page.book[page.current?.piece]?.stays;text:"Take off the bar";width:237;height:36;size:14;accent:"#ffac94";picked:true
                    onClicked:page.remove(page.current)}
                A.Chip {text:"‹  Add a piece";width:237;height:36;size:14;onClicked:page.home()}
            }
            Flow {
                width:parent.width-256;spacing:8
                Repeater {
                    id:lookItems;model:page.looks
                    Card {
                        required property var modelData
                        readonly property string look:modelData[0]
                        width:Math.floor((parent.width+8)/(page.width<800?2:4)-8);height:83;zoom:1.45;check:true
                        text:page.current?.piece==="internet"?({"twin-dials":"Dial",tower:"Towers"})[look]||modelData[1]:modelData[1]
                        chosen:page.current?.look===look;art:page.lookArt(page.current?.piece||"",look)
                        sample:text
                        onHoveredChanged:page.point(look,hovered)
                        onClicked:if(page.current)page.act(Object.assign(page.address(page.current),{op:"look",look:look}))
                    }
                }
            }
        }
    }
    Item {
        // Over the page, not inside its scroll: a piece lifted from the top row keeps its head.
        readonly property point at:{
            page.viewport.contentY
            return page.mapToItem(page.panel,page.seat.x+(page.cursor.x+page.grip.x-page.seat.x)*page.lift,page.seat.y+(page.cursor.y+page.grip.y-page.seat.y)*page.lift)
        }
        parent:page.panel;z:20;visible:page.open;x:at.x-width/2;y:at.y-height/2
        width:held.implicitWidth+22;height:58;scale:page.still?1:1+.07*page.lift
        RectangularShadow {anchors.fill:parent;radius:11;blur:22;offset.y:4+12*page.lift;color:Qt.rgba(0,0,0,.75*page.lift)}
        Rectangle {anchors.fill:parent;anchors.margins:-4;radius:15;color:"#2650d8df";opacity:page.lift}
        Rectangle {anchors.fill:parent;radius:11;color:page.surface;border.width:2;border.color:page.glow;opacity:page.lift}
        Face {id:held;part:page.hand?.part||({});awake:page.selected===page.idOf(part);anchors.centerIn:parent;width:implicitWidth;height:50}
    }
    Popup {
        id:savePopup;parent:Overlay.overlay;anchors.centerIn:parent;width:360;modal:true;focus:true;padding:18
        onOpened:nameField.forceActiveFocus()
        background:Rectangle {radius:10;color:"#101f33";border.color:page.glow}
        contentItem:Column {
            spacing:10
            A.Label {text:"Save as…";font.pixelSize:19}
            A.Label {visible:page.usingPad&&nameField.activeFocus;text:"↑ ↓  Letter     →  Next     ←  Erase";font.pixelSize:13}
            TextField {
                id:nameField;width:parent.width;maximumLength:40;placeholderText:"Name your bar";color:"white";selectByMouse:true
                background:Rectangle {radius:5;color:"#081322";border.color:"#477286"}
                onAccepted:if(save.enabled)save.click()
            }
            A.Label {visible:!!page.fit.error;text:page.fit.error;width:parent.width;wrapMode:Text.Wrap;color:"#ffac94"}
            A.Chip {id:save;text:"Save";enabled:!!nameField.text.trim()
                onClicked:page.act({op:"save",name:nameField.text},()=>savePopup.close())}
        }
    }
}
