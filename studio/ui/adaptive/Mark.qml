import QtQuick

Item {
    id:icon
    required property string name
    property bool pointed: false
    property bool shell: false
    // A choice brings its own color with its symbol. Pages use the table.
    property string tint: ""
    property bool halo: true
    readonly property color glow: tint||swatches[name]||"#5ee4ef"
    readonly property var swatches:({arcade:"#ff71b5",boombox:"#e080fc",boot:"#ff995a",bouncer:"#89afff",bruddy:"#ffda86",drip:"#ff787b",fit:"#b7a0ff",fluid:"#8ab7ff",kickflip:"#5de2c2",lingo:"#ff98dc",longboard:"#6bffeb",notices:"#bd94ff",password:"#ffa876",popups:"#8fd3ff",motion:"#9be8c8",power:"#ea8af4",report:"#ef87bb",roam:"#75d8fb",saving:"#b6f37d",studio:"#5ee4ef",topshelf:"#59dbd9",updates:"#94bdf7",walkthrough:"#efbb73",wallpapers:"#ffa38f",welcome:"#ffc577",windows:"#a4c4f9","windows-files":"#ffb56f",workspaces:"#c0acff",zone:"#a8a0ff",caps:"#f8cb84",wifi:"#66e9f2",clock:"#8be0ff"})
    readonly property var points:({backpack:0xf129e,hardware:0xf0379,bluetooth:0xf00af,privacy:0xf0498,appearance:0xf00e3,apps:0xf003b,arcade:0xf0297,boombox:0xf075a,boot:0xf0140,bouncer:0xf033e,bruddy:0xf0674,drip:0xf0238,fit:0xf01c0,fluid:0xf058c,kickflip:0xf01a6,lift:0xf029a,lingo:0xf018d,longboard:0xf03d8,mouse:0xf037d,notices:0xf009a,password:0xf0306,popups:0xf1941,motion:0xf15b2,power:0xf0425,report:0xf0361,roam:0xf05a9,saving:0xf032a,studio:0xf02c8,topshelf:0xf0140,updates:0xf0450,walkthrough:0xf00ba,wallpapers:0xf0e09,welcome:0xf0e46,windows:0xf0140,"windows-files":0xf024b,workspaces:0xf0328,zone:0xf0594,caps:0xf062e,wifi:0xf05a9,clock:0xf0150,
        water:0xf058c,matrix:0xf0628,snowflake:0xf0717,flame:0xf0238,sunset:0xf059a,pointer:0xf01c0,
        stars:0xf0674,rings:0xf0e95,smoke:0xf1799,spiral:0xf0898,grains:0xf0d7c,shards:0xf1873,drop:0xf0e0a,
        clear:0xf05cc,solid:0xf0764,palette:0xf03d8,spark:0xf1545,mirror:0xf11fd,dark:0xf0e4f,edge:0xf14fc,bolt:0xf140b,corner:0xf0763,
        pill:0xf0402,expand:0xf004c,wave:0xf0f2e,jelly:0xf0f01,still:0xf0374,star:0xf0ae2,feather:0xf06d3,flash:0xf0241,hammer:0xf08ea,
        leaf:0xf032a,cube:0xf01a6,grid:0xf02c1,rain:0xf0597,picture:0xf02e9,night:0xf0594})
    // Small marks come by the dozen, so the light and the drawn shapes are only there where they show.
    Loader {
        anchors.fill:parent;active:icon.halo
        sourceComponent:Canvas {
            id:light
            readonly property color glow:icon.glow
            onGlowChanged:requestPaint()
            onPaint:{
                const c=getContext("2d"), w=width/2,h=height/2
                c.reset()
                const g=c.createRadialGradient(w,h,0,w,h,w)
                g.addColorStop(0,Qt.alpha(glow,0.26));g.addColorStop(1,Qt.alpha(glow,0))
                c.fillStyle=g;c.fillRect(0,0,width,height)
            }
        }
    }
    Item {
        id:glyph;width:parent.width*0.58;height:width;anchors.centerIn:parent
        Text {
            visible:!["windows","topshelf","boombox","caps","bigbro","blossom","glitch"].includes(icon.name)
            anchors.centerIn:parent;font.family:"Symbols Nerd Font Mono";font.pixelSize:Math.round(glyph.width)
            color:icon.glow;text:String.fromCodePoint(icon.points[icon.name]||0xf0ae2)
        }
        Image {
            anchors.centerIn:parent
            visible:icon.name==="bigbro"
            source:visible?Qt.resolvedUrl("crystal.png"):""
            width:icon.width;height:width*88/324;mipmap:true
        }
        // A cherry blossom: five petals with a notch, on a 100 unit field.
        Loader {
            active:icon.name==="blossom";anchors.fill:parent
            sourceComponent:Canvas {
                readonly property color ink:icon.glow
                onInkChanged:requestPaint()
                onPaint:{
                    const c=getContext("2d"), petal=[[0,-7],[-26,-22],[-20,-52],[-7,-52],[0,-43],[7,-52],[20,-52],[26,-22],[0,-7]]
                    c.reset();c.scale(width/100,height/100);c.fillStyle=ink;c.beginPath()
                    for(let i=0;i<5;i++){
                        const a=i*Math.PI*.4, q=petal.map(p=>[50+p[0]*Math.cos(a)-p[1]*Math.sin(a),52+p[0]*Math.sin(a)+p[1]*Math.cos(a)])
                        c.moveTo(...q[0]);c.bezierCurveTo(...q[1],...q[2],...q[3]);c.lineTo(...q[4]);c.lineTo(...q[5]);c.bezierCurveTo(...q[6],...q[7],...q[8]);c.closePath()
                    }
                    c.fill()
                }
            }
        }
        // A picture that lost hold: slices of one block, pushed sideways.
        Repeater {
            model:icon.name==="glitch"?[[.16,.62],[0,.7],[.36,.64],[.1,.56],[.26,.6]]:0
            Rectangle {
                required property var modelData
                required property int index
                x:glyph.width*modelData[0];width:glyph.width*modelData[1]
                y:glyph.height*(.05+index*.19);height:Math.max(1.5,glyph.height*.13)
                color:icon.glow;opacity:index%2?.62:1
            }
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
