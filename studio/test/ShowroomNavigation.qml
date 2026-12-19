import QtQuick
import QtTest

Item {
    id: test
    required property var studio
    required property var rail
    required property var lobby
    required property var field
    required property var results
    required property var previewPane
    required property var openButton
    required property var grid
    required property string evidenceDir

    // These are the galleries promised by the six Showroom shortcuts.
    readonly property var routes: [
        ["longboard", "name"],
        ["wallpapers", "wallpaper.deck"],
        ["drip", "open_pool"],
        ["bouncer", "background"],
        ["boombox", "pack"],
        ["fit", "look"]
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

    function button(item, pageId) {
        if (item.pageId === pageId && item.clicked)
            return item
        for (const child of item.children) {
            const match = button(child, pageId)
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
        property bool dispatching: false
        onTriggered: {
            if (dispatching) return
            dispatching = true
            try { exercise() } finally { dispatching = false }
        }
        function exercise() {
            const [id, key] = routes[routeIndex]
            if (++attempts > 100) {
                fail(id + " step " + step + ": page=" + studio.page.id + ", option=" +
                     studio.option.key + ", showroom=" + studio.showroom + ", tiles=" + grid.count + ", errors=" + JSON.stringify(studio.errors))
                return
            }
            if (capturing) return
            switch (step) {
            case 0: {
                if (routeIndex === 0 && !lobby.item?.deck.option.providerDone) return
                const index = rail.model?.findIndex(entry => entry.p.id === id) ?? -1
                if (index < 0) return
                const entry = rail.model[index].p.navigation
                if (!entry?.title || !entry.subtitle)
                    return fail(id + " has no navigation labels")
                for (const term of [entry.title, entry.subtitle].concat(entry.aliases || [])) {
                    if (!studio.rows(term).some(row => row.p.id === id && row.o.key === key))
                        return fail(id + " was absent from search for " + term)
                }
                rail.positionViewAtIndex(index, ListView.Contain)
                rail.forceLayout()
                if (click(rail.itemAtIndex(index))) advance()
                break
            }
            case 1:
            case 5: {
                if (studio.showroom || studio.page.id !== id) return
                if (studio.option.key !== key)
                    return fail(id + " opened " + studio.option.key + " instead of " + key)
                if (!grid.visible || !grid.count || grid.count !== studio.option.choices?.length) return
                const values = JSON.stringify(grid.model.map(choice => choice.value))
                if (values !== JSON.stringify(studio.option.choices.map(choice => choice.value))) return
                if (step === 1) railChoices = values
                else if (railChoices !== values) return fail(id + " opened different choices")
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
                const card = button(lobby.item.contentItem, id)
                if (!card) return
                const target = rail.model.find(entry => entry.p.id === id).p.navigation
                if (!target || card.text !== target.title || card.caption !== target.subtitle)
                    return fail(id + " card and navigation disagree")
                lobby.item.reveal(card)
                advance()
                break
            }
            case 4:
                if (click(button(lobby.item.contentItem, id))) advance()
                break
            case 6:
                console.log("STUDIO_NAVIGATION_ROUTE " + id + " " + grid.count)
                if (routeIndex === routes.length - 1) {
                    field.forceActiveFocus()
                    field.text = "Cube"
                    advance()
                } else {
                    routeIndex++
                    step = 0
                    attempts = 0
                }
                break
            case 7: {
                if (!previewPane.visible || previewPane.row?.p.id !== "kickflip" || results.count < 2) return
                const item = results.itemAtIndex(1)
                if (!item) return
                events.mouseMove(item, item.width / 2, item.height / 2, -1, Qt.NoButton, Qt.NoModifier)
                advance()
                break
            }
            case 8:
                if (previewPane.row?.o.key !== "wrap") return
                events.mouseMove(openButton, 4, 4, -1, Qt.NoButton, Qt.NoModifier)
                advance()
                break
            case 9:
                if (previewPane.row?.o.key !== "wrap" || studio.page.id !== "fit" || studio.option.key !== "look")
                    return fail("leaving the row changed the preview or the underlying edit")
                if (click(openButton)) advance()
                break
            case 10:
                if (studio.page.id !== "kickflip" || studio.option.key !== "wrap" || previewPane.visible) return
                field.forceActiveFocus()
                field.text = "Wi Fi"
                advance()
                break
            case 11:
                if (previewPane.row?.p.id !== "roam" || !field.activeFocus) return
                events.keyClick(Qt.Key_Down, Qt.NoModifier, -1)
                advance()
                break
            case 12:
                if (previewPane.row?.o.key !== "roam.cooldown") return
                events.keyClick(Qt.Key_Return, Qt.NoModifier, -1)
                advance()
                break
            case 13:
                if (studio.page.id !== "roam" || studio.option.key !== "roam.cooldown" || field.text) return
                field.text = "match no setting anywhere"
                advance()
                break
            case 14:
                if (openButton.visible || previewPane.row || results.count) return
                events.keyClick(Qt.Key_Return, Qt.NoModifier, -1)
                field.text = "   "
                advance()
                break
            case 15:
                if (previewPane.visible || studio.option.key !== "roam.cooldown") return
                field.text = "zalgo.preset"
                advance()
                break
            case 16:
                if (previewPane.row?.o.key !== "zalgo.preset") return
                if (click(openButton)) advance()
                break
            case 17: {
                if (studio.option.key !== "zalgo.preset" || field.text) return
                const index = results.model.findIndex(r => r.o.key === "zalgo.preset")
                const item = results.itemAtIndex(index)
                if (!item?.visible) return
                const y = item.mapToItem(results, 0, 0).y
                if (y < -1 || y + item.height > results.height + 1) return
                running = false
                console.log("STUDIO_SEARCH_PASS hover click keyboard empty deep-link")
                console.log("STUDIO_NAVIGATION_PASS")
                Qt.quit()
                break
            }
            }
        }
    }
}
