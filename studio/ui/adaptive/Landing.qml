import QtQuick
import QtQuick.Controls as Controls
import "../Nav.js" as Nav
import "Home.js" as Home

Item {
    id:room
    required property var host
    readonly property var studio:host.studio
    readonly property bool beside:width>=1100
    readonly property int gap:beside?22:8
    readonly property int catalogWidth:beside?Math.round(Math.max(529,Math.min(730,width*.38))):width
    property var fields:({})
    property string snapshotDeck:""
    function snapshot(){
        const deck=studio.ridingDeck.name||""
        fields=Home.fields(studio,deck===snapshotDeck?fields:{})
        snapshotDeck=deck
    }
    // Big Bro's crystal is part of the desktop in the picture. His settings are in Toggles.
    readonly property var entries:{
        const him=studio.elsewhere.find(p=>p.id==="bigbro")
        return him?Object.assign({},catalog.entries,{bigbro:{id:"bigbro",title:Nav.pageTitle(him)+" ↗",brand:Nav.info(him)[1]+" ↗"}}):catalog.entries
    }
    property string pointed:""
    readonly property var highlights:studio.homeHighlights.filter(item=>{
        const page=studio.pages.find(p=>p.id===item.page)
        return page&&studio.options(page).some(o=>o.key===item.key)
    })
    function fresh(id){return highlights.some(item=>item.page===id)}
    function summary(id){return Home.summary(id,fields,studio.ridingDeck)}
    function art(key){return Home.artwork(studio,fields[key])}
    function open(id,key){
        if(!key){host.openPage(id);return}
        const page=studio.pages.find(p=>p.id===id)
        const setting=page&&studio.options(page).find(o=>o.key===key)
        if(setting)host.open({page,setting})
        else host.openPage(id)
    }
    function move(key){return catalog.move(key)}
    // Featured routes now share the same buttons as the full index.
    readonly property QtObject tiles:QtObject {
        readonly property var ids:Object.keys(Nav.featuredOptions).filter(id=>!!catalog.entries[id])
        readonly property int count:ids.length
        function itemAt(index){return catalog.button(ids[index])}
    }

    // Read only the owners represented in the scene. Yield between reads,
    // stop on departure, and let the editor share any in-flight request.
    readonly property var owners:["topshelf","bruddy","mouse","drip","kickflip","bouncer","zone","boot","notices","fluid","arcade","power"]
    property string changedOwner:""
    function nextOwner(){
        if(!visible||host.toggles||reading||host.writing)return
        for(const id of changedOwner?[changedOwner,...owners]:owners){
            const p=studio.pages.find(page=>page.id===id)
            if(!p?.facts_pending||p.facts_requested)continue
            reading=true
            p.facts_requested=true
            studio.refreshFacts(p,studio.generation,()=>{
                reading=false
                Qt.callLater(nextOwner)
            })
            break
        }
    }
    property bool reading:false
    // Build once on first visit. Returning to Home should not have to
    // decode the wallpaper and all the thumbnails again.
    function updateMap(){
        if(visible){
            map.active=true
            nextOwner()
        }else pointed=""
    }
    onVisibleChanged:updateMap()
    Component.onCompleted:{snapshot();updateMap()}
    Connections {
        target:room.studio
        function onDefaultsRestored(pageId){
            // A full reset retires the individual restore points, too.
            const next=Object.assign({},room.studio.history)
            for(const id of Object.keys(next))if(JSON.parse(id)[0]===pageId)delete next[id]
            room.studio.history=next
        }
        function onPagesChanged(){room.snapshot()}
        function onRevisionChanged(){room.snapshot()}
        function onGenerationChanged(){Qt.callLater(room.nextOwner)}
        function onPendingChanged(){
            if(room.restoring&&!room.studio.pending[room.restoring])room.restoring=""
            const id=Object.keys(room.studio.pending).find(k=>room.studio.pending[k])
            if(id)room.changedOwner=JSON.parse(id)[0]
            else Qt.callLater(room.nextOwner)
        }
    }

    // Only advertise restore points the existing editor actually retains.
    readonly property var changes:{
        studio.revision
        return Object.keys(studio.history).reverse().map(id=>{
            const [pageId,key]=JSON.parse(id)
            const page=studio.pages.find(p=>p.id===pageId)
            const setting=page&&studio.options(page).find(o=>o.key===key)
            return setting?{id,page,setting,prior:studio.history[id]}:null
        }).filter(Boolean)
    }
    readonly property var last:changes[0]
    readonly property string problem:changes.map(c=>studio.errors[c.id]).find(Boolean)||""
    function ready(change){
        return !!change&&!host.writing&&!studio.spin&&!change.page.fact_error&&
            !change.page.facts_pending&&!studio.loadingChoices[change.id]&&!["pending","failed"].includes(change.setting.source)
    }
    readonly property bool canUndo:ready(last)
    property string restoring:""
    readonly property bool undoing:!!restoring&&!!studio.pending[restoring]
    function undo(change=last){
        if(!ready(change))return
        restoring=change.id
        studio.write(studio.undoUsesReset(change.setting,change.prior)?"unset":"set",change.prior.value,true,false,change.page,change.setting)
        if(!studio.pending[restoring])restoring=""
    }

    readonly property bool tall:beside&&height>=900
    readonly property int rightEdge:width-catalogWidth
    Loader {
        id:map
        active:false
        sourceComponent:DesktopMap {landing:room}
        width:room.beside?room.width-room.catalogWidth-room.gap:room.width
        height:room.beside?parent.height:Math.round(Math.max(270,Math.min(width*.54,parent.height-news.height-recent.height-476)))
    }
    Item {
        id:news
        visible:room.highlights.length>0
        x:room.rightEdge;y:room.beside?0:map.height+room.gap
        width:room.catalogWidth;height:visible?(room.tall?128:68):0
        Label {
            height:24;text:"NEW IN THIS UPDATE";font.pixelSize:11;font.letterSpacing:1.3
            font.weight:Font.DemiBold;color:"#ffcf77"
        }
        Row {
            y:24;spacing:7;width:parent.width;height:parent.height-y
            Repeater {
                model:room.highlights.length
                Controls.AbstractButton {
                    id:feature
                    required property int index
                    readonly property var item:room.highlights[index]
                    readonly property string route:item?.page||""
                    readonly property string brand:room.entries[route]?.brand||""
                    readonly property string sample:room.art(route+"."+item?.key)
                    width:(news.width+7)/Math.max(1,room.highlights.length)-7;height:parent.height
                    objectName:"feature-"+route
                    hoverEnabled:true;activeFocusOnTab:true;padding:0
                    HoverHandler {cursorShape:Qt.PointingHandCursor}
                    Accessible.name:brand+", "+item?.heading
                    Keys.onReturnPressed:click()
                    onClicked:room.open(route,item.key)
                    background:Rectangle {
                        radius:5;color:feature.hovered?"#233f51":"#102035"
                        border.color:feature.activeFocus?"white":feature.hovered?"#74e9df":"#284059"
                    }
                    contentItem:Item {
                        Image {
                            visible:room.tall;x:4;y:3;width:parent.width-8;height:Math.max(0,parent.height-48)
                            source:visible?feature.sample:"";asynchronous:true;mipmap:true;fillMode:Image.PreserveAspectFit
                        }
                        Label {
                            x:8;y:parent.height-42;width:parent.width-16;height:21
                            color:"#80eade";font.pixelSize:12;text:feature.brand+"   →"
                        }
                        Label {
                            x:8;y:parent.height-23;width:parent.width-16;height:20
                            font.weight:Font.DemiBold;font.pixelSize:14;text:feature.item?.heading||""
                        }
                    }
                }
            }
        }
    }
    Item {
        id:recent
        x:room.rightEdge;y:room.height-height;width:room.catalogWidth
        height:room.tall?28+Math.max(1,Math.min(room.changes.length,3))*35:40
        Label {
            id:changed
            width:135;height:room.tall?28:parent.height
            text:"CHANGED LATELY";font.pixelSize:11;font.letterSpacing:1.3
            color:"#a4c6d8";font.weight:Font.DemiBold
        }
        Column {
            x:room.tall?0:changed.width;y:room.tall?changed.height:0;width:parent.width-x
            Label {
                visible:!room.last;width:parent.width;height:35
                text:"No changes to undo";font.pixelSize:13;color:"#a4c6d8"
            }
            Repeater {
                model:room.changes.slice(0,room.tall?3:1)
                Item {
                    id:edit
                    required property var modelData
                    width:parent.width;height:35
                    Label {
                        width:restore.x-8;height:parent.height;font.pixelSize:14
                        text:[Nav.info(edit.modelData.page)[1],edit.modelData.setting.label,
                              Home.label(room.fields[edit.modelData.page.id+"."+edit.modelData.setting.key])].filter(Boolean).join("  ·  ")
                    }
                    Chip {
                        id:restore;anchors.right:parent.right;y:3;width:78;height:29
                        enabled:room.ready(edit.modelData)
                        text:room.restoring===edit.modelData.id?"Undoing…":"↶  Undo"
                        Accessible.name:"Undo "+edit.modelData.setting.label
                        onClicked:room.undo(edit.modelData)
                    }
                }
            }
        }
    }
    Directory {
        id:catalog
        host:room.host;landing:room;beside:true
        x:room.rightEdge;y:news.y+news.height
        width:room.catalogWidth;height:Math.max(0,recent.y-y)
    }
    readonly property string hovered:catalog.pointed
}
