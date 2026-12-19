import QtQuick
import QtTest
import "../ui/adaptive" as Adaptive
import "../ui/adaptive/Home.js" as Home
import "../ui/StudioRoutes.js" as Routes

TestCase {
    name: "StudioHome"
    function page(id, title, keys, subtitle="") {
        return {id, title, navigation:{title, subtitle},
                sections:[{title,options:keys.map(key=>({key,type:"choice",label:key}))}]}
    }
    readonly property var pages:[
        page("topshelf","Top Shelf",["profile","meter_layout"],"The bar"),
        page("bigbro","Big Bro",["copies.check_every_file","bigbro.voice","bigbro.hey_bro"],"Voice and tools"),
        page("backpack","Backpack",["backup"]),
        page("bruddy","Little Bro",["enabled"],"Desktop pet"),
        page("future","New page",["choice"])
    ]
    function test_installedRoutes() {
        for(const desktop of [true,false]){
            const entries=Home.entries(pages,desktop,"Studio")
            compare(!!entries["@Launcher"],desktop)
            compare(!!entries["@Popups"],desktop)
            compare(!!entries["@Notifications"],desktop)
            compare(entries["@Devices"].link.args,["hardware"])
            compare(entries.topshelf.brand,"Top Shelf")
            compare(entries.bigbro.title,"Big Bro · Voice and tools")
            compare(entries.bruddy.title,"Little Bro · Desktop pet")
            for(const count of [2,3]){
                const columns=Home.columns(entries,count)
                const destinations=[].concat(...columns).filter(r=>r.id).map(r=>r.id)
                compare(destinations.sort(),Object.keys(entries).sort())
                verify(destinations.includes("future"))
            }
        }
    }
    function test_directAndPlainNames() {
        for(const [query,id] of [
                ["top shelf","topshelf"],["the bar","topshelf"],["meters","topshelf.meter_layout"],
                ["big bro","bigbro"],["Big Bro voice","bigbro.bigbro.voice"],["voice","bigbro.bigbro.voice"],
                ["Hey Bro","bigbro.bigbro.hey_bro"],["backup","backpack"],["little bro","bruddy"]]){
            compare(Routes.index(pages,query,"",true)[0]?.id,id,query)
        }
        compare(Routes.index(pages,"top shelf","",true)[0].setting.key,"meter_layout")
        compare(Routes.index(pages,"app launcher","",true)[0].link.args,["studio","launcher"])
        compare(Routes.index(pages,"notification rules","",true)[0].link.args,["studio","notifications"])
    }
    Component {
        id:pet
        Adaptive.LittleBro {deck:"hyperborea"}
    }
    function test_savedCharacters(){
        for(const on of [true,false]){
            const fields={"bigbro.bigbro.hey_bro":{current:on},
                          "bruddy.enabled":{current:on?"on":"off",choices:[{value:"on",label:"On"},{value:"off",label:"Off"}]},
                          "bruddy.head":{current:"match"},"bruddy.body":{current:"skater"},
                          "bruddy.more_skater":{current:true}}
            compare(Home.summary("bigbro",fields,{}),on?"Hey Bro on":"Hey Bro off")
            const figure=createTemporaryObject(pet,this,{fields})
            compare(figure.material,1)
            compare(figure.status,Image.Ready)
            compare(figure.sourceClipRect,Qt.rect(144,272,144,136))
            compare(Home.summary("bruddy",fields,{}),on?"On":"Off")
            compare(figure.body,2)
            compare(figure.opacity,on?1:.25)
            figure.deck="business"
            compare(figure.material,8)
            figure.deck="unknown"
            compare(figure.material,0)
        }
    }
    function test_undoKeepsUnrelatedArtDuringRefresh() {
        const shelf=page("topshelf","Top Shelf",["meter_layout"])
        const pet=page("bruddy","Little Bro",["enabled","head"])
        const model={pages:[shelf,pet],options:p=>p.sections[0].options}
        model.options(shelf)[0].current="wings"
        model.options(pet)[0].current="off"
        model.options(pet)[1].current="match"
        const before=Home.fields(model)
        const reload=JSON.parse(JSON.stringify(model.pages))
        model.pages=reload
        for(const p of reload){
            p.facts_pending=true
            for(const option of model.options(p))option.current=null
        }
        const during=Home.fields(model,before)
        compare(during["topshelf.meter_layout"].current,"wings")
        compare(during["bruddy.head"].current,"match")
        reload[0].facts_pending=false
        model.options(reload[0])[0].current="labels-right"
        const restored=Home.fields(model,during)
        compare(restored["topshelf.meter_layout"].current,"labels-right")
        compare(Home.summary("bruddy",restored,{}),"Off")
        reload[1].facts_pending=false
        reload[1].fact_error="Read failed"
        compare(Home.summary("bruddy",Home.fields(model,restored),{}),"")
        model.pages=[]
        compare(Object.keys(Home.fields(model,restored)),[])
    }
    function test_snapshotWaitsForOwner() {
        const shelf=page("topshelf","Top Shelf",["meter_layout"])
        const option=shelf.sections[0].options[0]
        option.current="a"
        option.choices=[{value:"a",label:"First"},{value:"b",label:"Second"}]
        const model={pages:[shelf],options:p=>p.sections[0].options}
        shelf.facts_pending=true
        compare(Home.summary("topshelf",Home.fields(model),{}),"")
        shelf.facts_pending=false
        option.current="b"
        compare(Home.summary("topshelf",Home.fields(model),{}),"Second")
        shelf.fact_error="Read failed"
        compare(Home.summary("topshelf",Home.fields(model),{}),"")
    }
}
