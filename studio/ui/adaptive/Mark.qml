import QtQuick

Item {
    id:icon
    required property string name
    property bool pointed: false
    property bool shell: false
    readonly property color glow: swatches[name]||"#5ee4ef"
    readonly property var swatches:({arcade:"#ff71b5",boombox:"#e080fc",boot:"#ff995a",bouncer:"#89afff",bruddy:"#ffda86",drip:"#ff787b",fit:"#b7a0ff",fluid:"#8ab7ff",kickflip:"#5de2c2",lingo:"#ff98dc",longboard:"#6bffeb",notices:"#bd94ff",password:"#ffa876",power:"#ea8af4",report:"#ef87bb",roam:"#75d8fb",saving:"#b6f37d",topshelf:"#59dbd9",updates:"#94bdf7",walkthrough:"#efbb73",wallpapers:"#ffa38f",welcome:"#ffc577",windows:"#a4c4f9","windows-files":"#ffb56f",workspaces:"#c0acff",zone:"#a8a0ff",caps:"#f8cb84",wifi:"#66e9f2"})
    readonly property var points:({backpack:0xf129e,hardware:0xf0379,bluetooth:0xf00af,privacy:0xf0498,appearance:0xf00e3,apps:0xf003b,arcade:0xf0297,boombox:0xf075a,boot:0xf0140,bouncer:0xf033e,bruddy:0xf0674,drip:0xf0238,fit:0xf01c0,fluid:0xf058c,kickflip:0xf01a6,lift:0xf029a,lingo:0xf018d,longboard:0xf03d8,mouse:0xf037d,notices:0xf009a,password:0xf0306,power:0xf0425,report:0xf0361,roam:0xf05a9,saving:0xf032a,topshelf:0xf0140,updates:0xf0450,walkthrough:0xf00ba,wallpapers:0xf0e09,welcome:0xf0e46,windows:0xf0140,"windows-files":0xf024b,workspaces:0xf0328,zone:0xf0594,caps:0xf062e,wifi:0xf05a9})
    Canvas {
        anchors.fill:parent
        onPaint:{
            const c=getContext("2d"), w=width/2,h=height/2
            c.reset()
            const g=c.createRadialGradient(w,h,0,w,h,w)
            g.addColorStop(0,Qt.alpha(icon.glow,0.26));g.addColorStop(1,Qt.alpha(icon.glow,0))
            c.fillStyle=g;c.fillRect(0,0,width,height)
        }
    }
    Item {
        id:glyph;width:parent.width*0.58;height:width;anchors.centerIn:parent
        Text {
            visible:!["windows","topshelf","boombox","caps","bigbro"].includes(icon.name)
            anchors.centerIn:parent;font.family:"Symbols Nerd Font Mono";font.pixelSize:Math.round(glyph.width)
            color:icon.glow;text:String.fromCodePoint(icon.points[icon.name]||0xf0ae2)
        }
        Image {
            anchors.centerIn:parent
            visible:icon.name==="bigbro"
            source:visible?Qt.resolvedUrl("crystal.png"):""
            width:icon.width;height:width*88/324;mipmap:true
        }
        Item {
            anchors.fill:parent;visible:icon.name==="windows"
            Rectangle {x:0;y:parent.height*0.3;width:parent.width*0.65;height:parent.height*0.6;color:"#152239";border.color:icon.glow;border.width:1.6;radius:2}
            Rectangle {x:parent.width*0.31;y:parent.height*0.08;width:parent.width*0.68;height:parent.height*0.6;color:"#1b324b";border.color:icon.glow;border.width:1.6;radius:2
                Rectangle {x:2;y:3;height:1.4;width:parent.width*0.42;color:icon.glow}}
        }
        Item {
            anchors.fill:parent;visible:icon.name==="topshelf"
            Rectangle {width:parent.width;height:parent.height*0.76;anchors.centerIn:parent;color:"#112232";border.color:icon.glow;border.width:1.6;radius:2
                Rectangle {x:3;y:3;height:3;width:parent.width-6;color:icon.glow}}
        }
        Column {
            visible:icon.name==="caps";anchors.centerIn:parent;spacing:2
            Repeater {
                model:3
                Rectangle {
                    required property int index
                    width:glyph.width;height:2;color:icon.glow;radius:1
                    Rectangle {width:4;height:4;x:parent.width*(parent.index===1?0.61:0.21);y:-1;radius:2;color:"#f8d38b"}
                }
            }
        }
        Row {
            visible:icon.name==="boombox";anchors.centerIn:parent;spacing:1
            Repeater {model:5;Rectangle {required property int index;width:Math.max(2,glyph.width/7);height:glyph.height*[0.48,0.72,1,0.63,0.32][index];y:(glyph.height-height)*0.5;radius:1;color:icon.glow}}
        }
    }
}
