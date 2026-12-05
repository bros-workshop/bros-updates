import QtQuick
import QtTest

Item {
    id: test
    required property var studio
    required property var rail
    required property var lobby
    required property var grid
    required property string evidenceDir

    // These are the galleries promised by the six Showroom shortcuts.
    readonly property var routes: [
        ["longboard", "Decks", "name"],
        ["wallpapers", "Wallpapers", "wallpaper.deck"],
        ["drip", "Effects", "open_pool"],
        ["bouncer", "Lock screen", "background"],
        ["boombox", "Sounds", "pack"],
        ["fit", "Cursor", "look"]
    ]
    property int routeIndex: 0
    property int step: 0
    property int attempts: 0
    property string railChoices: ""
    property bool capturing: false

    TestEvent { id: events }

    function click(item) {
        return item && item.visible && item.enabled &&
            events.mouseClick(item, item.width / 2, item.height / 2, Qt.LeftButton, Qt.NoModifier, -1)
    }

    function button(item, label) {
        if (item.text === label && item.clicked)
            return item
        for (const child of item.children) {
            const match = button(child, label)
            if (match) return match
        }
        return null
    }

    function advance() {
        step++
        attempts = 0
    }

    function fail(message) {
        console.error("STUDIO_NAVIGATION_FAIL " + message)
        Qt.quit()
    }

    function capture(name) {
        capturing = true
        parent.grabToImage(result => {
            if (!result.saveToFile(evidenceDir + "/decks-" + name + ".png")) {
                fail("Could not save Decks " + name)
                return
            }
            capturing = false
            advance()
        })
    }

    Timer {
        interval: 150
        running: true
        repeat: true
        onTriggered: {
            const [id, label, key] = routes[routeIndex]
            if (++attempts > 100) {
                fail(label + " step " + step + ": page=" + studio.page.id + ", option=" +
                     studio.option.key + ", showroom=" + studio.showroom + ", tiles=" + grid.count + ", errors=" + JSON.stringify(studio.errors))
                return
            }
            if (capturing) return
            switch (step) {
            case 0: {
                if (routeIndex === 0 && !lobby.item?.deck.option.providerDone) return
                const index = rail.model?.findIndex(entry => entry.p.id === id) ?? -1
                if (index < 0) return
                rail.positionViewAtIndex(index, ListView.Contain)
                rail.forceLayout()
                if (click(rail.itemAtIndex(index))) advance()
                break
            }
            case 1:
            case 5: {
                if (studio.showroom || studio.page.id !== id) return
                if (studio.option.key !== key)
                    return fail(label + " opened " + studio.option.key + " instead of " + key)
                if (!grid.visible || !grid.count || grid.count !== studio.option.choices?.length) return
                const values = JSON.stringify(grid.model.map(choice => choice.value))
                if (values !== JSON.stringify(studio.option.choices.map(choice => choice.value))) return
                if (step === 1) railChoices = values
                else if (railChoices !== values) return fail(label + " opened different choices")
                if (routeIndex === 0) capture(step === 1 ? "rail" : "card")
                else advance()
                break
            }
            case 2:
                rail.positionViewAtBeginning()
                rail.forceLayout()
                if (click(rail.headerItem)) advance()
                break
            case 3: {
                if (!lobby.item) return
                const card = button(lobby.item.contentItem, label)
                if (!card) return
                lobby.item.reveal(card)
                advance()
                break
            }
            case 4:
                if (click(button(lobby.item.contentItem, label))) advance()
                break
            case 6:
                console.log("STUDIO_NAVIGATION_ROUTE " + id + " " + grid.count)
                if (++routeIndex === routes.length) {
                    running = false
                    console.log("STUDIO_NAVIGATION_PASS")
                    Qt.quit()
                } else {
                    step = 0
                    attempts = 0
                }
                break
            }
        }
    }
}
