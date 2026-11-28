import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "Glyphs.js" as G

Flickable {
    id: showroom
    required property var studio
    signal browse(var page, var option)

    clip: true
    contentWidth: width
    contentHeight: body.implicitHeight
    boundsBehavior: Flickable.StopAtBounds
    ScrollBar.vertical: ScrollBar {}

    readonly property var cards: [
        {
            page: "longboard",
            icon: "palette",
            key: "name",
            title: "Decks",
            hint: "Ride a different look"
        },
        {
            page: "wallpapers",
            icon: "wallpaper",
            key: "wallpaper.deck",
            title: "Wallpapers",
            hint: "Set the view behind your windows"
        },
        {
            page: "drip",
            icon: "flame",
            key: "open_pool",
            choice: "stardust",
            title: "Effects",
            hint: "Give windows an entrance"
        },
        {
            page: "bouncer",
            icon: "lock",
            key: "background",
            choice: "monolith",
            title: "Lock screen",
            hint: "Choose what waits behind the glass"
        },
        {
            page: "boombox",
            icon: "wave-sine",
            key: "pack",
            choice: "glass",
            title: "Sounds",
            hint: "Hear a pack before riding it"
        },
        {
            page: "fit",
            icon: "cursor",
            key: "look",
            choice: "deck",
            title: "Cursor",
            hint: "Set your pointer’s look"
        }
    ]
    readonly property var deck: resolve(cards[0])
    readonly property string wallpaper: deck.choice.preview?.image ? studio.localUrl(deck.choice.preview.image.replace(/[^/]+$/, "wallpaper.jpg")) : ""
    readonly property bool previewReady: heroTile.imageReady && previewCount === cardTiles.count
    readonly property int previewCount: {
        let count = 0;
        for (let i = 0; i < cardTiles.count; i++) {
            const tile = cardTiles.itemAt(i);
            if (tile && (!tile.visible || tile.imageReady))
                ++count;
        }
        return count;
    }

    function resolve(card) {
        studio.revision;
        const page = studio.pages.find(p => p.id === card.page) || {};
        const option = studio.options(page).find(o => o.key === card.key) || {};
        const choices = option.choices || [];
        const choice = choices.find(c => c.value === card.choice) || choices.find(c => c.value === option.current) || choices[0] || {};
        return {
            page,
            option,
            choice
        };
    }

    function reveal(control) {
        const y = control.mapToItem(body, 0, 0).y;
        if (y < contentY)
            contentY = y;
        else if (y + control.height > contentY + height)
            contentY = Math.max(0, Math.min(contentHeight - height, y + control.height - height));
    }

    component Tile: Button {
        id: tile
        property string sample: ""
        property string movie: ""
        property string caption: ""
        property string tagline: ""
        property bool hero: false
        property string symbol: ""
        readonly property bool lit: visualFocus || hovered
        readonly property bool imageReady: art.status === Image.Ready
        focusPolicy: Qt.StrongFocus
        padding: hero ? 24 : 13
        onActiveFocusChanged: if (activeFocus)
            showroom.reveal(this)

        background: Rectangle {
            color: studio.panel
            radius: 7
            clip: true
            Image {
                id: art
                anchors.right: parent.right
                anchors.top: parent.top
                anchors.bottom: parent.bottom
                width: tile.hero ? parent.width * 0.76 : parent.width
                source: tile.sample
                asynchronous: true
                sourceSize.width: tile.hero ? 1500 : 540
                fillMode: Image.PreserveAspectCrop
                opacity: tile.lit ? 0.94 : (tile.hero ? 0.78 : 0.65)
            }
            MotionPreview {
                anchors.fill: art
                movie: tile.movie
                requested: tile.hovered && !studio.calm
                fillMode: Image.PreserveAspectCrop
                opacity: art.opacity
            }
            Rectangle {
                anchors.fill: parent
                gradient: Gradient {
                    orientation: tile.hero ? Gradient.Horizontal : Gradient.Vertical
                    GradientStop {
                        position: 0
                        color: tile.hero ? studio.panel : "transparent"
                    }
                    GradientStop {
                        position: tile.hero ? 0.31 : 0.28
                        color: tile.hero ? studio.panel : "transparent"
                    }
                    GradientStop {
                        position: tile.hero ? 0.76 : 0.66
                        color: tile.hero ? "transparent" : Qt.rgba(studio.base.r, studio.base.g, studio.base.b, 0.82)
                    }
                    GradientStop {
                        position: 1
                        color: tile.hero ? "transparent" : studio.base
                    }
                }
            }
            Rectangle {
                anchors.fill: parent
                radius: parent.radius
                color: "transparent"
                border.color: tile.lit ? studio.accent : Qt.lighter(studio.panel, 1.5)
            }
        }
        contentItem: ColumnLayout {
            spacing: tile.hero ? 6 : 3
            Item {
                Layout.fillHeight: true
                visible: !tile.hero
            }
            Label {
                visible: tile.hero
                text: tile.caption
                font.family: studio.face
                font.pixelSize: 12
                font.weight: Font.DemiBold
                color: studio.accent
                Layout.fillWidth: true
                elide: Text.ElideRight
            }
            RowLayout {
                spacing: 8
                Label {
                    visible: !!tile.symbol
                    text: tile.symbol
                    font.family: "Symbols Nerd Font Mono"
                    font.pixelSize: 15
                    color: studio.accent
                }
                Label {
                    Layout.fillWidth: true
                    text: tile.text
                    font.family: studio.face
                    font.pixelSize: tile.hero ? (tile.width > 760 ? 44 : 36) : 17
                    font.weight: Font.DemiBold
                    color: studio.ink
                    elide: Text.ElideRight
                }
                Label {
                    visible: !tile.hero
                    text: "↗"
                    color: tile.lit ? studio.accent : studio.dim
                    font.pixelSize: 14
                }
            }
            Label {
                Layout.fillWidth: true
                text: tile.hero ? tile.tagline : tile.caption
                font.family: studio.face
                font.pixelSize: 12
                color: studio.dim
                elide: Text.ElideRight
            }
        }
    }

    ColumnLayout {
        id: body
        width: showroom.width
        spacing: 12

        Label {
            text: "Your desktop"
            color: studio.ink
            font.family: studio.face
            font.pixelSize: 26
            font.weight: Font.DemiBold
        }

        Tile {
            id: heroTile
            Layout.fillWidth: true
            Layout.preferredHeight: Math.min(360, Math.max(154, showroom.height * 0.35))
            hero: true
            enabled: !!showroom.deck.page.id
            text: showroom.deck.choice.label || studio.ridingDeck.title || "Decks"
            tagline: showroom.deck.choice.help || studio.ridingDeck.blurb || ""
            caption: "Current deck"
            sample: studio.localUrl(showroom.deck.choice.preview?.image || studio.ridingDeck.image) || showroom.wallpaper
            onClicked: showroom.browse(showroom.deck.page, showroom.deck.option)
        }

        GridLayout {
            Layout.fillWidth: true
            columns: showroom.width < 640 ? 2 : 3
            columnSpacing: 10
            rowSpacing: 10
            Repeater {
                id: cardTiles
                model: showroom.cards
                Tile {
                    required property var modelData
                    readonly property var route: showroom.resolve(modelData)
                    visible: !!route.page.id
                    Layout.fillWidth: true
                    Layout.preferredWidth: 1
                    Layout.minimumWidth: 1
                    Layout.preferredHeight: Math.min(202, Math.max(108, showroom.height * 0.235))
                    text: modelData.title
                    caption: modelData.hint
                    symbol: G.g(modelData.icon)
                    sample: modelData.page === "wallpapers" ? showroom.wallpaper : studio.localUrl(route.choice.preview?.image)
                    movie: route.choice.opt_in ? "" : studio.localUrl(route.choice.preview?.loop || route.choice.preview?.anim || route.choice.preview?.animation)
                    onClicked: showroom.browse(route.page, route.option)
                }
            }
        }
    }
}
