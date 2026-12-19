import QtQuick
import QtQuick.Controls as Controls
import "Home.js" as Home

Item {
    id:map
    required property var landing
    property var pointedTarget:null
    readonly property var app:landing.studio
    readonly property var entries:landing.entries
    readonly property var fields:landing.fields
    readonly property bool compact:height<440
    readonly property bool wide:width>=850
    readonly property var deck:app.ridingDeck
    readonly property string picture:app.localUrl(deck.desktop||deck.wallpaper||app.rootPath+"/qoopa/assets/house-stock.jpg")
    readonly property color edge:"#70f6e5"
    readonly property color gold:"#ffce79"
    readonly property int inset:compact?8:wide?18:11
    readonly property string layout:fields["topshelf.meter_layout"]?.current||""
    readonly property var scenes:[
        ["wallpapers","Wallpaper"],["drip","Window motion"],["kickflip","Workspace cube"],
        ["bouncer","Lock screen"],["zone","Screensaver"],["boot","Startup"]
    ].filter(item=>!!entries[item[0]])
    function label(key){return Home.label(fields[key])}
    function art(key){return landing.art(key)}

    component Target:Controls.AbstractButton {
        id:target
        required property string route
        property string key:""
        property color tint:map.edge
        readonly property bool lit:hovered||activeFocus||map.landing.hovered===route
        readonly property var entry:map.entries[route]
        readonly property string current:key?map.label(route+"."+key):map.landing.summary(route)
        visible:!!entry
        objectName:"map-"+route+(key?"-"+key:"")
        Accessible.name:[entry?.title,key?text:"",current].filter(Boolean).join(", ")
        padding:0;activeFocusOnTab:true;hoverEnabled:true
        onHoveredChanged:{
            if(hovered||map.pointedTarget===target){
                map.pointedTarget=hovered?target:null
                map.landing.pointed=hovered?route:""
            }
        }
        Keys.onReturnPressed:click()
        Keys.onEnterPressed:click()
        onClicked:map.landing.open(route,key)
        background:Rectangle {
            color:target.lit?Qt.alpha(target.tint,.13):"transparent"
            border.width:target.lit?2:0;border.color:target.activeFocus?"white":target.tint
        }
    }
    component Tag:Target {
        id:tag
        readonly property bool narrow:map.width<650
        height:map.compact?23:28;width:Math.ceil(tagTitle.implicitWidth)
        background:Canvas {
            property bool lit:tag.lit
            onLitChanged:requestPaint()
            onWidthChanged:requestPaint()
            onHeightChanged:requestPaint()
            onPaint:{
                const c=getContext("2d"),w=width-.5,h=height-.5
                c.reset();c.beginPath();c.moveTo(.5,6);c.lineTo(6,.5);c.lineTo(w,.5)
                c.lineTo(w,h-6);c.lineTo(w-6,h);c.lineTo(.5,h);c.closePath()
                c.fillStyle=lit?"#163c50":"#091727";c.fill()
                c.strokeStyle=lit?"white":Qt.alpha(tag.tint,.66);c.stroke()
                const halo=c.createRadialGradient(12,h/2,0,12,h/2,11)
                halo.addColorStop(0,Qt.alpha(tag.tint,.6));halo.addColorStop(1,Qt.alpha(tag.tint,0))
                c.fillStyle=halo;c.fillRect(1,1,22,h-1)
                c.translate(12,h/2);c.rotate(Math.PI/4);c.fillStyle=tag.tint;c.fillRect(-3,-3,6,6)
            }
        }
        contentItem:Label {
            id:tagTitle;leftPadding:tag.narrow?19:22;rightPadding:tag.narrow?5:9
            font.pixelSize:tag.narrow?12:13;font.letterSpacing:tag.narrow?-.22:0;font.weight:Font.DemiBold
            text:tag.text||tag.entry?.subtitle||tag.entry?.brand||""
        }
    }
    // The lower half of each 656 × 168 owner still is the busy meter row.
    // The thin bar uses just its indicator groups, without tiny labels.
    readonly property var indicators:({
        "labels-right":[[30,104,114,44],[234,101,25,48],[361,103,24,44],[386,104,55,20],[448,109,121,32]],
        "four-questions":[[64,104,39,42],[177,104,69,42],[469,105,111,19]],
        horizon:[[103,102,78,44],[305,102,79,44],[457,110,122,30]],
        wings:[[11,104,28,43],[102,104,53,43],[319,104,54,43],[437,104,27,43],[468,110,121,30]],
        "twin-dials":[[49,119,39,29],[143,119,37,29],[293,119,38,29],[388,119,37,29],[429,109,121,32]],
        spine:[[127,103,53,44],[346,103,53,44],[502,109,122,32]],
        headline:[[125,99,46,31],[300,99,46,31],[355,109,121,32]]
    })
    component MeterRow:Item {
        clip:true
        Image {
            source:map.art("topshelf.meter_layout");mipmap:true
            width:parent.width;height:parent.height*2;y:-parent.height
            fillMode:Image.PreserveAspectFit
        }
    }
    component Picture:Image {
        asynchronous:true;retainWhileLoading:true;clip:true;mipmap:true;sourceSize.width:740
        fillMode:Image.PreserveAspectCrop
    }
    Label {
        id:title
        width:parent.width*.48;height:map.compact?22:map.wide?40:32
        text:"DESKTOP PREVIEW"+(map.deck.title?"    /    "+map.deck.title:"")
        color:"#a3c4d9";font.pixelSize:map.wide?13:11;font.weight:Font.DemiBold;font.letterSpacing:1
    }
    Label {
        anchors.right:parent.right;width:parent.width*.51;height:title.height
        horizontalAlignment:Text.AlignRight;font.pixelSize:map.wide?14:12;color:"#b0ccdc"
        readonly property string focusId:map.landing.pointed||map.landing.hovered
        readonly property string details:map.pointedTarget?.current||map.landing.summary(focusId)
        readonly property string destination:map.pointedTarget?.key?map.pointedTarget.text:map.entries[focusId]?.title||""
        text:focusId&&map.entries[focusId]?[destination,details].filter(Boolean).join("    ·    "):
             "Select a preview to open it"
    }
    Item {
        id:desk
        y:title.height;width:parent.width;height:strip.y-y-(map.compact?0:14)
        clip:true
        Picture {anchors.fill:parent;source:map.picture;sourceSize.width:1440}
        Rectangle {anchors.fill:parent;color:"#28061123"}
        Target {route:"wallpapers";anchors.fill:parent;contentItem:Item {}}

        Rectangle {
            id:profile
            width:parent.width;height:bar.visible?(map.compact?24:map.wide?35:30):0
            visible:height>0
            color:Qt.alpha("#0b1020",(map.fields["topshelf.opacity"]?.current??90)/100)
            Target {
                route:"topshelf";key:"profile";text:"Bar layout"
                width:parent.width-profileMeters.width;height:parent.height
                contentItem:Row {
                    leftPadding:map.inset;spacing:map.inset
                    Label {height:parent.height;font.family:"Symbols Nerd Font Mono";text:String.fromCodePoint(0xf0349)}
                    Label {height:parent.height;font.pixelSize:13;text:map.deck.title||"";font.weight:Font.DemiBold}
                    Row {
                        spacing:5;anchors.verticalCenter:parent.verticalCenter
                        Repeater {
                            model:map.fields["workspaces.count"]?.current||0
                            Rectangle {
                                required property int index
                                width:7;height:7;rotation:45;color:Qt.hsla(index/Math.max(1,map.fields["workspaces.count"]?.current||1),.8,.67,1)
                            }
                        }
                    }
                }
            }
            Target {
                route:"topshelf";key:"meter_layout";text:"Meter layout"
                id:profileMeters;objectName:"desk-meters"
                anchors.right:parent.right;width:gauges.implicitWidth+map.inset*2;height:parent.height
                visible:!!entry&&!!map.indicators[map.layout]&&!!map.art("topshelf.meter_layout")
                contentItem:Item {
                    Row {
                        id:gauges;spacing:map.wide?10:6;anchors.centerIn:parent
                        Repeater {
                            model:map.indicators[map.layout]||[]
                            Image {
                                required property var modelData
                                source:map.art("topshelf.meter_layout");mipmap:true
                                sourceClipRect:Qt.rect(...modelData)
                                width:Math.round(sourceClipRect.width*profile.height/65)
                                height:Math.round(sourceClipRect.height*profile.height/65)
                                anchors.verticalCenter:parent.verticalCenter
                            }
                        }
                    }
                }
            }
        }
        Rectangle {
            id:bar;y:profile.height
            width:parent.width;height:visible?(map.compact?47:map.wide&&map.height>600?83:66):0
            visible:!!map.entries.topshelf;color:"#ef0a1526"
            Prism {anchors.fill:parent;edge:map.gold;beam:true}
            Target {
                id:shelf
                width:Math.floor(parent.width*.34);height:parent.height
                route:"topshelf";tint:map.gold
                contentItem:Item {
                    Label {
                        id:barName;x:map.inset;y:map.compact?1:6;height:parent.height*.44
                        text:shelf.entry?.brand||"";font.pixelSize:map.wide?21:17;font.weight:Font.DemiBold
                    }
                    Label {
                        x:barName.x+barName.width+9;width:parent.width-x-5;height:barName.height;y:barName.y
                        text:shelf.entry?.subtitle||"";font.pixelSize:13;color:"#afd0e1"
                    }
                    Label {
                        x:map.inset;y:parent.height*.51;width:parent.width-x-5;height:parent.height*.39
                        text:[map.label("topshelf.profile"),map.label("topshelf.placement"),map.label("topshelf.opacity")].filter(Boolean).join("  ·  ")
                        color:map.gold;font.pixelSize:map.wide?14:12
                    }
                }
            }
            Target {
                id:meters
                route:"topshelf";key:"meter_layout";text:"Meter layout";tint:map.gold
                x:shelf.width;width:parent.width-x;height:parent.height
                visible:!!entry&&!!map.app.pages.find(p=>p.id==="topshelf"&&map.app.options(p).some(o=>o.key===key))
                contentItem:Item {
                    Rectangle {y:7;height:parent.height-14;width:1;color:"#547184"}
                    Label {
                        id:meterName;x:map.inset;y:map.compact?1:6;height:parent.height*.44
                        text:meters.text;font.pixelSize:map.wide?18:15;font.weight:Font.DemiBold
                    }
                    Rectangle {
                        x:meterName.x+meterName.width+7;y:meterName.y+(meterName.height-height)/2
                        width:36;height:16;radius:2;color:map.gold;visible:map.landing.fresh("topshelf")
                        Label {anchors.centerIn:parent;font.pixelSize:10;font.bold:true;color:"#091320";text:"NEW"}
                    }
                    Label {
                        x:map.inset;y:parent.height*.51;width:parent.width*.42-x;height:parent.height*.39
                        color:map.gold;text:(meters.current||"Choose layout")+"   →";font.pixelSize:map.wide?15:13
                    }
                    MeterRow {
                        x:parent.width*.43;width:parent.width-x-map.inset
                        height:Math.min(parent.height*.8,width*84/656);anchors.verticalCenter:parent.verticalCenter
                    }
                }
            }
            Rectangle {anchors.bottom:parent.bottom;width:parent.width;height:1;color:"#a3ffd280"}
        }

        Item {
            id:scene;y:bar.y+bar.height;width:parent.width;height:parent.height-y
            readonly property int pad:map.compact?6:10
            readonly property int winHeight:height-2*pad
            readonly property int winWidth:Math.floor((width-3*pad)/2)
            readonly property bool small:winHeight<280
            readonly property int ledge:winHeight-(map.compact?6:small?9:Math.max(15,Math.round((winHeight-360)*.18)))
            readonly property int mid:Math.round(winHeight*(small&&!map.compact ? .40 : .44))
            component WindowFrame:Rectangle {
                property bool active:false
                width:scene.winWidth;height:scene.winHeight;y:scene.pad
                radius:Math.min(25,Number(map.fields["windows.window.rounding"]?.current??0))
                color:Qt.alpha(map.app.panel,map.fields["windows.window.opacity_"+(active?"active":"inactive")]?.current??.8)
                border.width:Math.min(4,Number(map.fields["windows.window.border"]?.current??1))
                border.color:active?map.app.accent:map.fields["windows.window.border_inactive"]?.current||"#759cbb"
            }
            WindowFrame {
                id:files;x:scene.pad;active:true
                Target {
                    route:"appearance";x:map.inset;y:4;width:parent.width-x*2;height:scene.mid-6
                    contentItem:Item {
                        Label {
                            id:fileTitle;height:scene.small?20:34
                            text:"Files    /    Home";font.family:map.app.face;font.pixelSize:scene.small?12:15;font.weight:Font.DemiBold
                        }
                        Label {
                            x:fileTitle.width+8;height:fileTitle.height;width:parent.width-x;horizontalAlignment:Text.AlignRight
                            color:"#b6cddd";font.pixelSize:12
                            text:[map.label("appearance.fit.font_ui"),map.label("appearance.fit.icon_style")].filter(Boolean).join("  ·  ")
                        }
                        Column {
                            id:places;y:fileTitle.height;width:visible?parent.width*.25:0
                            visible:scene.winHeight>=370
                            Repeater {
                                model:["Home","Downloads","Pictures","Music","Trash"]
                                Label {
                                    required property string modelData
                                    width:places.width;height:(places.parent.height-places.y)/5
                                    font.pixelSize:13;color:"#b6cddd";text:modelData
                                }
                            }
                        }
                        Grid {
                            id:folders;x:places.width;y:fileTitle.height
                            width:parent.width-x;height:parent.height-y
                            columns:scene.small?4:3
                            Repeater {
                                model:folders.columns===4?4:6
                                Item {
                                    required property int index
                                    width:folders.width/folders.columns;height:folders.height/(scene.small?1:2)
                                    Item {
                                        id:folder;width:Math.min(60,parent.width*.64,(parent.height-caption.height)*1.13)
                                        height:width*.8;anchors.horizontalCenter:parent.horizontalCenter
                                        y:(parent.height-caption.height-height)/2
                                        readonly property color tone:["#72c9f8","#ff88c4","#52d9c4","#ffcf71","#9daef2","#cc9aff"][parent.index]
                                        Rectangle {width:parent.width*.48;height:parent.height*.45;radius:width*.12;color:Qt.darker(parent.tone,1.24)}
                                        Rectangle {
                                            width:parent.width;height:parent.height*.85;y:parent.height-height;radius:width*.09
                                            gradient:Gradient {
                                                GradientStop {position:0;color:Qt.darker(folder.tone,1.33)}
                                                GradientStop {position:1;color:folder.tone}
                                            }
                                        }
                                    }
                                    Label {
                                        id:caption;width:parent.width;height:parent.height>52&&width>=68?19:0;visible:height>0
                                        anchors.bottom:parent.bottom;horizontalAlignment:Text.AlignHCenter;font.pixelSize:12
                                        text:["Desktop","Documents","Downloads","Pictures","Music","Videos"][parent.index]
                                    }
                                }
                            }
                        }
                    }
                }
                Tag {route:"appearance";x:map.inset;y:scene.mid}
                Target {
                    id:crystal;route:"bigbro"
                    x:map.inset;y:big.y-height-2
                    width:height*324/88
                    height:Math.max(20,Math.min(88,parent.width*.17,big.y-scene.mid-big.height-2))
                    contentItem:Image {source:"crystal.png";mipmap:true;fillMode:Image.PreserveAspectFit}
                }
                Tag {
                    id:big;x:map.inset;y:scene.ledge-height;route:"bigbro"
                    text:["Big Bro",current].filter(Boolean).join(narrow?" · ":"  ·  ")
                }
                Target {
                    id:pet;route:"bruddy"
                    width:height*144/136;height:Math.min(122,files.width*.27,little.y-scene.mid-7)
                    x:little.x+(little.width-width)/2;y:little.y-height
                    contentItem:LittleBro {fields:map.fields;deck:map.deck.name||""}
                }
                Tag {
                    id:little;route:"bruddy"
                    x:parent.width-width-scene.pad;y:scene.ledge-height
                    text:["Little Bro",current].filter(Boolean).join(narrow?" · ":"  ·  ")
                }
            }
            WindowFrame {
                id:terminal;x:files.x+files.width+scene.pad
                Target {
                    id:welcome;route:"lingo"
                    x:Math.max(12,map.inset)
                    y:notice.visible?notice.y+notice.height+(scene.small?5:12):scene.pad
                    width:parent.width-2*x;height:Math.max(0,scene.mid-y-(scene.small?4:10))
                    clip:true
                    contentItem:Item {
                        Image {
                            width:Math.min(parent.width,parent.height*5.4,440);height:width*9/16
                            anchors.horizontalCenter:parent.horizontalCenter
                            y:parent.height*.5-height*.41
                            source:map.art("lingo.welcome");asynchronous:true;retainWhileLoading:true;opacity:.88
                        }
                    }
                }
                Column {
                    visible:scene.winHeight>=365;x:map.inset;y:scene.mid+34
                    spacing:6
                    Label {font.family:"monospace";font.pixelSize:13;text:"~  "+map.deck.title;color:map.edge}
                    Label {font.family:"monospace";font.pixelSize:13;text:"   Meter layout  →  "+meters.current;color:map.gold;visible:!!meters.current}
                    Label {font.family:"monospace";font.pixelSize:13;text:"~  ▉";visible:scene.winHeight>440}
                }
                Target {
                    id:notice;route:"topshelf";key:"notify_style";text:"Notifications"
                    readonly property bool tall:scene.mid>=140
                    tint:"#cdadff"
                    anchors.right:parent.right;anchors.rightMargin:map.inset;y:scene.pad
                    width:Math.min(tall?245:228,parent.width-map.inset*2)
                    height:tall?54:29
                    visible:!!entry&&width>=218&&scene.mid-y-height>=29&&!!map.fields["topshelf.notify_style"]
                    background:Rectangle {
                        color:notice.lit?"#263c55":"#f20b1223";radius:4
                        Prism {anchors.fill:parent;edge:notice.tint;beam:true}
                        border.width:notice.lit?2:1;border.color:notice.lit?"white":"#a28ad5"
                    }
                    contentItem:Item {
                        Label {
                            x:notice.tall?12:7;height:parent.height
                            font.family:"Symbols Nerd Font Mono";font.pixelSize:notice.tall?24:17
                            text:String.fromCodePoint(0xf009a);color:notice.tint
                        }
                        Label {
                            id:alertTitle;x:notice.tall?46:31;y:notice.tall?5:0
                            height:notice.tall?22:parent.height
                            text:notice.text;font.pixelSize:notice.tall?15:12;font.weight:Font.DemiBold
                        }
                        Label {
                            x:notice.tall?alertTitle.x:alertTitle.x+alertTitle.width+10;y:notice.tall?26:0
                            height:notice.tall?22:parent.height
                            text:notice.tall?"Meeting in 5 minutes":"Meeting in 5 min"
                            font.pixelSize:notice.tall?14:12;color:"#d4cbef"
                        }
                    }
                }
                Tag {
                    id:effects;route:"mouse";x:map.inset;y:scene.ledge-height
                }
                Tag {
                    id:shell;route:"lingo";anchors.right:parent.right;anchors.rightMargin:map.inset;y:scene.ledge-height
                }
                Item {
                    id:pointer
                    x:map.inset;width:Math.min(parent.width*.47,225)
                    height:Math.min(90,scene.winHeight*.25)
                    y:effects.y-height-3
                    DeskPointer {
                        id:cursor;anchors.fill:parent;fields:map.fields
                        size:Math.min(height*.8,Math.max(24,(map.fields["fit.size"]?.current||48)*.9))
                    }
                    Target {
                        route:"mouse";width:parent.width-cursor.size;height:parent.height
                        contentItem:Item {}
                    }
                    Target {
                        route:"fit";x:parent.width-width;width:cursor.size;height:parent.height
                        contentItem:Item {}
                    }
                }
                Tag {route:"fit";x:pointer.x+pointer.width+4;y:pointer.y+pointer.height*.29}
                Tag {route:"windows";x:map.inset;y:scene.mid}
            }
        }
        Rectangle {anchors.fill:parent;color:"transparent";border.color:"#7785eae7"}
    }
    Row {
        id:strip
        y:parent.height-height;width:parent.width
        height:map.compact?0:Math.min(map.height*(map.landing.beside ? .22 : .19),map.width*.14)
        visible:!map.compact;spacing:map.wide?12:7
        Repeater {
            model:map.scenes.length
            Target {
                id:tile
                required property int index
                readonly property var modelData:map.scenes[index]
                route:modelData[0];text:modelData[1]
                width:(strip.width+strip.spacing)/map.scenes.length-strip.spacing;height:strip.height
                contentItem:Item {
                    Picture {
                        id:shot;x:1;y:2;width:parent.width-2;height:parent.height-(strip.height>=89?47:28)
                        source:tile.route==="wallpapers"?map.picture:map.art(tile.route+"."+Home.keys[tile.route])
                    }
                    Label {
                        x:2;y:shot.height+4;width:parent.width-4;height:22
                        text:tile.text;color:tile.lit?map.edge:"#edf6ff";font.pixelSize:map.wide?14:13;font.weight:Font.DemiBold
                    }
                    Label {
                        visible:strip.height>=89;x:2;y:parent.height-21;width:parent.width-4;height:19
                        text:tile.current
                        color:"#9fbed4";font.pixelSize:12
                    }
                }
            }
        }
    }
}
