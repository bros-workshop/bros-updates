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
    readonly property var swatches:({arcade:"#ff71b5",holidays:"#ffd166",boombox:"#e080fc",boot:"#ff995a",bouncer:"#89afff",bruddy:"#ffda86",drip:"#ff787b",fit:"#b7a0ff",fluid:"#8ab7ff",highfive:"#ffc46b",kickflip:"#5de2c2",lingo:"#ff98dc",longboard:"#6bffeb","low-hp":"#ff6b74",notices:"#bd94ff",password:"#ffa876",popups:"#8fd3ff",motion:"#9be8c8",power:"#ea8af4",report:"#ef87bb",roam:"#75d8fb",saving:"#b6f37d",studio:"#5ee4ef",topshelf:"#59dbd9",updates:"#94bdf7",walkthrough:"#efbb73",wallpapers:"#ffa38f",welcome:"#ffc577",windows:"#a4c4f9",workspaces:"#c0acff",zone:"#a8a0ff",caps:"#f8cb84",keyboard:"#9fe3b4",wifi:"#66e9f2",clock:"#8be0ff",peek:"#8fe3d0"})
    readonly property var points:({holidays:0xf1545,backpack:0xf129e,hardware:0xf0379,bluetooth:0xf00af,privacy:0xf0498,appearance:0xf00e3,apps:0xf003b,arcade:0xf0297,boombox:0xf075a,boot:0xf0140,bouncer:0xf033e,bruddy:0xf0674,drip:0xf0238,fit:0xf01c0,fluid:0xf058c,highfive:0xf0e46,kickflip:0xf01a6,lift:0xf029a,lingo:0xf018d,longboard:0xf03d8,"low-hp":0xf05f6,mouse:0xf037d,notices:0xf009a,password:0xf0306,popups:0xf1941,motion:0xf15b2,power:0xf0425,report:0xf0361,roam:0xf05a9,saving:0xf032a,studio:0xf02c8,topshelf:0xf0140,updates:0xf0450,walkthrough:0xf00ba,wallpapers:0xf0e09,welcome:0xf0e46,windows:0xf0140,workspaces:0xf0328,zone:0xf0594,caps:0xf062e,keyboard:0xf030c,wifi:0xf05a9,clock:0xf0150,peek:0xf0208,
        water:0xf058c,matrix:0xf0628,snowflake:0xf0717,flame:0xf0238,sunset:0xf059a,pointer:0xf01c0,
        stars:0xf0674,rings:0xf0e95,smoke:0xf1799,spiral:0xf0898,grains:0xf0d7c,shards:0xf1873,drop:0xf0e0a,
        clear:0xf05cc,solid:0xf0764,palette:0xf03d8,spark:0xf1545,mirror:0xf11fd,dark:0xf0e4f,edge:0xf14fc,bolt:0xf140b,corner:0xf0763,
        pill:0xf0402,expand:0xf004c,wave:0xf0f2e,jelly:0xf0f01,still:0xf0374,star:0xf0ae2,feather:0xf06d3,flash:0xf0241,hammer:0xf08ea,
        leaf:0xf032a,cube:0xf01a6,grid:0xf02c1,rain:0xf0597,picture:0xf02e9,night:0xf0594,
        restore:0xf02da,eject:0xf01ea,send:0xf048a,ticket:0xf0362,link:0xf0337,play:0xf040a,house:0xf02dc,folders:0xf0253,console:0xf018d,care:0xf04d9,
        stopwatch:0xf051b,deep:0xf0349,chart:0xf0128,sleep:0xf0a93,wake:0xf009e,scene:0xf00de,checkup:0xf05f6,log:0xf09ee,games:0xf0296,
        rocket:0xf14de,palm:0xf1055,plug:0xf06a5,battery:0xf0079,wake_up:0xf0599,sunrise:0xf059c,eclipse:0xf0f65,wand:0xf0068,rabbit:0xf0907})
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
            visible:!["windows","topshelf","boombox","caps","bigbro","blossom","dust","glitch","hole"].includes(icon.name)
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
        // Powder off a wing: grains in a curl, large where they are near and fine where they drift off.
        Loader {
            active:icon.name==="dust";anchors.fill:parent
            sourceComponent:Canvas {
                readonly property color ink:icon.glow
                onInkChanged:requestPaint()
                onPaint:{
                    const c=getContext("2d")
                    c.reset();c.scale(width/100,height/100);c.fillStyle=ink
                    for(let i=0;i<26;i++){
                        const t=i/25, side=((i*37)%11/10-.5)*(8+34*t), a=2.5-4.2*t, r=12+31*t
                        c.globalAlpha=1-.55*t*((i*7)%3)/2;c.beginPath()
                        c.arc(50+(r+side*.45)*Math.cos(a),54+(r+side*.45)*Math.sin(a)*.92,(i%3?2.6:6.2)*(1.15-.55*t),0,Math.PI*2);c.fill()
                    }
                }
            }
        }
        // A black hole: the disc, a ring close around it that is brighter on the side turning toward you, and one long arm in.
        Loader {
            active:icon.name==="hole";anchors.fill:parent
            sourceComponent:Canvas {
                readonly property color ink:icon.glow
                onInkChanged:requestPaint()
                onPaint:{
                    const c=getContext("2d")
                    c.reset();c.scale(width/100,height/100);c.fillStyle=ink;c.strokeStyle=ink;c.lineCap="round"
                    for(let i=0;i<48;i++){
                        const a=i*Math.PI/24
                        c.globalAlpha=.45+.55*Math.pow(.5-.5*Math.cos(a),1.5);c.lineWidth=4+6*(.5-.5*Math.cos(a))
                        c.beginPath();c.arc(50,50,27,a,a+Math.PI/22);c.stroke()
                    }
                    for(let k=0;k<2;k++)for(let i=0;i<20;i++){
                        const t=i/19,a=Math.PI*k-.5+2.1*t,r=48-13*t
                        c.globalAlpha=.25+.6*t;c.beginPath();c.arc(50+r*Math.cos(a),50+r*Math.sin(a),1.2+2.2*t,0,Math.PI*2);c.fill()
                    }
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
