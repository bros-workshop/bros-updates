import QtQuick
import QtQuick.Controls as C
import QtQuick.Layouts
import Quickshell

Item {
    id: rules
    required property var studio
    readonly property var opt: studio.option
    readonly property var entries: opt.current || ({})
    readonly property var names: Object.keys(entries)
    readonly property var catalog: studio.options(studio.page)
    readonly property bool busy: !!studio.pending[studio.token] || !!studio.page.facts_pending
    readonly property bool ready: !busy && !studio.page.fact_error && !!opt.can_set
    readonly property bool choosing: picker.visible || appMenu.visible
    readonly property bool compact: width < 750
    readonly property int bodySize: Math.max(14, Math.ceil(Qt.application.font.pixelSize))
    readonly property int controlHeight: Math.max(36, bodySize + 19)
    readonly property int gap: compact ? 9 : 12
    property var apps: []
    property string selected: ""
    property string lastEdit: ""
    property string beforeNew: ""
    property alias viewport: scroll
    property var edits: ({})
    property bool pattern: false
    property bool separate: false
    property string custom: ""
    readonly property bool existing: names.includes(selected)
    readonly property string matcher: pattern ? input.text.trim() : selected
    readonly property var saved: existing ? entries[selected] : ({})
    readonly property var fields: opt.fields || []
    readonly property bool dirty: (existing && matcher !== selected) ||
        fields.some(f => String(value(f.name) ?? "") !== String(saved[f.name] ?? ""))
    readonly property bool draft: dirty || pattern || !!custom || (!existing && (!!matcher || !!names.length))
    readonly property bool duplicate: selected !== matcher && names.includes(matcher)
    readonly property bool invalid: fields.some(f => f.type === "number" && !valid(f, value(f.name)))
    readonly property bool empty: !fields.some(f => value(f.name) !== undefined)
    readonly property string problem: studio.page.fact_error || studio.errors[studio.token] ||
        (duplicate ? "That app already has a rule. Choose it from the app list." :
         invalid ? "Use 0.15–10 seconds in steps of 0.05." :
         dirty && !matcher ? (pattern ? "Enter a pattern." : "Choose an app for these effects.") : "")

    // Drip searches the class with an ECMAScript regex. A launcher is a literal whole class.
    function exact(id) {
        return "class:^" + id.replace(/[.*+?^${}()|[\]\\]/g, "\\$&") + "$"
    }
    function appList() {
        const installed = DesktopEntries.applications.values.filter(e => !e.noDisplay && e.name)
            .sort((a, b) => a.name.localeCompare(b.name))
        const byId = new Map(), used = new Set(), savedKeys = new Set()
        const rows = []
        for (const e of installed) {
            byId.set(e.id.toLowerCase(), e)
            if (e.startupClass) byId.set(e.startupClass.toLowerCase(), e)
        }
        function add(id, entry, group) {
            if (!id || /[;\n\r]|=>/.test(id) || used.has(id)) return
            used.add(id)
            const key = exact(id)
            const keys = [key, key.slice(6), id, "class:" + id]
            const saved = keys.find(k => names.includes(k) && !savedKeys.has(k))
            if (saved) savedKeys.add(saved)
            const name = entry?.name || id.split(".").pop().replace(/[-_]/g, " ")
            rows.push({key: saved || key, name, id, icon: entry?.icon || id, group, saved: !!saved})
        }
        const running = new Set()
        for (const id of apps) {
            const entry = byId.get(id.toLowerCase()) || DesktopEntries.heuristicLookup(id)
            if (entry) running.add(entry.id)
            add(id, entry, "Open windows")
        }
        rows.sort((a, b) => a.name.localeCompare(b.name))
        for (const e of installed)
            if (!running.has(e.id)) add(e.startupClass || e.id, e, "Installed apps")
        for (const key of names)
            if (!savedKeys.has(key))
                rows.push({key, name: key, id: key, icon: "", group: "Saved patterns", saved: true})
        return rows
    }
    readonly property var appRows: appList()
    readonly property var activeApp: appRows.find(row => row.key === selected)
    function value(key) {
        return Object.prototype.hasOwnProperty.call(edits, key) ? edits[key] : saved[key]
    }
    function change(key, val) {
        studio.mark(studio.page, opt, "")
        edits = Object.assign({}, edits, {[key]: val === "" ? undefined : val})
    }
    function valid(field, raw) {
        if (raw === undefined) return custom !== field.name
        if (raw === saved[field.name]) return true
        const n = Number(raw), ticks = n / field.step
        return /^(?:\d+\.?\d*|\.\d+)$/.test(String(raw)) && (n === 0 || (n >= 0.15 && n <= field.max))
            && Math.abs(ticks - Math.round(ticks)) < 1e-7
    }
    function select(name) {
        selected = name
        pattern = false
        custom = ""
        input.text = ""
        separate = saved.open_duration !== undefined || saved.close_duration !== undefined
        edits = {}
        studio.mark(studio.page, opt, "")
    }
    function cancelDraft() {
        if (!draft || busy) return false
        select(existing ? selected : names.includes(beforeNew) ? beforeNew : names[0] || "")
        appButton.forceActiveFocus()
        return true
    }
    function save(remove) {
        if (!ready || (remove ? !existing : !saveButton.enabled)) return
        const result = Object.assign(Object.create(null), entries)
        const rule = Object.assign({}, saved)
        for (const f of fields) {
            const v = value(f.name)
            if (v === undefined) delete rule[f.name]
            else rule[f.name] = f.type === "number" ? Number(v) : v
        }
        if (existing && selected !== matcher) delete result[selected]
        if (remove || !Object.keys(rule).length) delete result[matcher]
        else result[matcher] = rule
        lastEdit = matcher
        studio.write("set", result)
    }
    function pool(key) { return catalog.find(o => o.key === key + "_pool") }
    function effectLabel(key, v) {
        if (v === undefined) return "Use Drip setting"
        return String(v).split("|").map(s => pool(key)?.choices?.find(c => c.value === s)?.label
            || ({none:"None", shuffle:"Shuffle", random:"Weighted random"})[s] || s).join(" + ")
    }
    Component.onCompleted: {
        select(names[0] || "")
        if (!names.length) Qt.callLater(() => { if (rules && rules.visible) appButton.forceActiveFocus() })
        studio.run(["apps"], result => { if (rules && result.ok) rules.apps = result.apps || [] })
    }
    Connections {
        target: rules.studio
        function onGenerationChanged() {
            rules.select(rules.names.includes(rules.lastEdit) ? rules.lastEdit :
                         rules.existing ? rules.selected : rules.names[0] || "")
        }
    }
    Keys.onPressed: event => {
        if (event.modifiers & Qt.ControlModifier && event.key === Qt.Key_Return && saveButton.enabled) {
            rules.save(false)
            event.accepted = true
        }
    }
    component Note: Text {
        font.family: "Inter"
        font.pixelSize: rules.bodySize
        color: "#bdd3e3"
        textFormat: Text.PlainText
        wrapMode: Text.Wrap
        verticalAlignment: Text.AlignVCenter
        Accessible.role: Accessible.StaticText
        Accessible.name: text
    }
    component Entry: C.TextField {
        id: field
        Layout.fillWidth: true
        Layout.minimumWidth: 1
        Layout.preferredHeight: rules.controlHeight
        leftPadding: 11
        selectByMouse: true
        font.family: "Inter"
        font.pixelSize: rules.bodySize + 1
        color: "#ecf8ff"
        placeholderTextColor: "#a5c4d8"
        selectionColor: "#236b81"
        selectedTextColor: "white"
        background: Rectangle {
            color: "#0a1728"
            radius: 6
            border.width: field.activeFocus ? 2 : 1
            border.color: field.activeFocus ? "#6cf4ef" : "#405c75"
        }
    }
    component Action: Chip {
        size: rules.bodySize
        Layout.preferredHeight: rules.controlHeight
        onActiveFocusChanged: if (activeFocus) rules.reveal(this)
    }
    component Choice: Action {
        id: button
        property var labels: []
        property int current: 0
        property string title: ""
        signal chosen(int index)
        function open() { picker.show(button) }
        Accessible.name: title + " " + text
        rightPadding: 31
        leftPadding: 11
        Layout.minimumWidth: 1
        Layout.fillWidth: true
        contentItem: Note {
            color: "#ecf8ff"
            text: button.text
            wrapMode: Text.NoWrap
            elide: Text.ElideRight
            font.weight: Font.DemiBold
        }
        Note {
            anchors.right: parent.right
            anchors.rightMargin: 11
            anchors.verticalCenter: parent.verticalCenter
            text: "▾"
            color: "#72ebe8"
        }
        onClicked: open()
        Keys.onDownPressed: open()
        Keys.onUpPressed: open()
    }
    C.Popup {
        id: picker
        property var button
        readonly property var labels: button?.labels || []
        parent: C.Overlay.overlay
        focus: true
        modal: true
        dim: false
        padding: 5
        width: Math.min(parent.width - 24, Math.max(button?.width || 0, 205))
        height: Math.min(parent.height - 28, labels.length * rules.controlHeight + 10, 360)
        function show(source) {
            button = source
            const point = source.mapToItem(parent, 0, 0)
            x = Math.min(point.x, parent.width - width - 12)
            y = Math.max(8, Math.min(point.y + source.height + 3, parent.height - height - 8))
            open()
            choices.currentIndex = Math.max(0, source.current)
            choices.positionViewAtIndex(choices.currentIndex, ListView.Contain)
            choices.forceActiveFocus()
        }
        function accept(index) {
            close()
            button.forceActiveFocus()
            button.chosen(index)
        }
        background: Rectangle { color: "#0c1a2b"; radius: 7; border.color: "#63d9df" }
        contentItem: ListView {
            id: choices
            clip: true
            model: picker.labels
            boundsBehavior: Flickable.StopAtBounds
            C.ScrollBar.vertical: C.ScrollBar {}
            Keys.onReturnPressed: picker.accept(currentIndex)
            Keys.onEnterPressed: picker.accept(currentIndex)
            Keys.onSpacePressed: picker.accept(currentIndex)
            delegate: Chip {
                required property int index
                required property string modelData
                width: choices.width - 6
                height: rules.controlHeight
                picked: ListView.isCurrentItem
                quiet: true
                activeFocusOnTab: false
                text: modelData
                size: rules.bodySize
                onClicked: picker.accept(index)
            }
        }
    }
    component AppIcon: Rectangle {
        id: tile
        required property var entry
        width: 26; height: 26; radius: 6
        color: art.status === Image.Ready ? "transparent" : "#244459"
        Note {
            anchors.centerIn: parent
            visible: art.status !== Image.Ready
            text: tile.entry?.name.slice(0, 1).toUpperCase() || "+"
            color: "#91f4eb"
            font.bold: true
        }
        Image {
            id: art
            anchors.fill: parent
            fillMode: Image.PreserveAspectFit
            sourceSize: Qt.size(48, 48)
            readonly property string iconName: tile.entry?.icon || ""
            source: !iconName ? "" : iconName.startsWith("/") ? rules.studio.localUrl(iconName)
                : Quickshell.iconPath(iconName, true)
        }
    }
    C.Popup {
        id: appMenu
        parent: C.Overlay.overlay
        focus: true
        modal: true
        dim: false
        padding: 10
        width: Math.min(parent.width - 32, Math.max(410, Math.min(560, appButton.width)))
        height: Math.min(392, parent.height - 48)
        function show(term) {
            const point = appButton.mapToItem(parent, 0, appButton.height + 4)
            x = Math.min(point.x, parent.width - width - 16)
            y = Math.max(12, Math.min(point.y, parent.height - height - 12))
            open()
            search.text = term
            search.cursorPosition = term.length
            search.forceActiveFocus()
            list.currentIndex = list.count ? 0 : -1
            list.positionViewAtBeginning()
        }
        function accept(row) {
            if (!row) return
            close()
            if (rules.existing) rules.beforeNew = rules.selected
            rules.select(row.key)
            appButton.forceActiveFocus()
        }
        background: Rectangle { radius: 10; color: "#0b192a"; border.color: "#70e6e1" }
        contentItem: ColumnLayout {
            spacing: 5
            Entry {
                id: search
                objectName: "appSearch"
                placeholderText: "Search apps"
                Accessible.name: placeholderText
                Keys.onDownPressed: list.incrementCurrentIndex()
                Keys.onUpPressed: list.decrementCurrentIndex()
                onAccepted: appMenu.accept(list.model[list.currentIndex])
            }
            ListView {
                id: list
                objectName: "appResults"
                Layout.fillWidth: true
                Layout.fillHeight: true
                clip: true
                boundsBehavior: Flickable.StopAtBounds
                C.ScrollBar.vertical: C.ScrollBar {}
                model: {
                    const term = search.text.trim().toLowerCase()
                    return rules.appRows.filter(row => (row.name + " " + row.id).toLowerCase().includes(term))
                }
                onModelChanged: { currentIndex = model.length ? 0 : -1; positionViewAtBeginning() }
                Note {
                    visible: !list.count
                    width: parent.width
                    height: 64
                    text: "No apps found. Try another name or match by pattern."
                    horizontalAlignment: Text.AlignHCenter
                }
                delegate: Column {
                    id: row
                    required property int index
                    required property var modelData
                    width: list.width - 6
                    Note {
                        visible: !row.index || list.model[row.index - 1]?.group !== row.modelData.group
                        width: parent.width
                        height: 30
                        leftPadding: 8
                        text: row.modelData.group
                        font.weight: Font.DemiBold
                        color: "#89eae3"
                    }
                    Chip {
                        width: parent.width
                        height: rules.controlHeight + 4
                        quiet: true
                        picked: row.ListView.isCurrentItem
                        activeFocusOnTab: false
                        text: row.modelData.name
                        contentItem: RowLayout {
                            spacing: 10
                            AppIcon { entry: row.modelData }
                            Note {
                                Layout.fillWidth: true
                                text: row.modelData.name
                                wrapMode: Text.NoWrap
                                elide: Text.ElideRight
                                color: "#f0f7ff"
                            }
                            Note { visible: row.modelData.saved; text: "Has a rule"; color: "#90eae4" }
                        }
                        onClicked: appMenu.accept(row.modelData)
                    }
                }
            }
        }
    }
    component Speed: RowLayout {
        id: speed
        required property string key
        required property string title
        readonly property var field: rules.fields.find(f => f.name === key)
        readonly property var val: rules.value(key)
        readonly property var presets: [undefined, 0, 0.25, 0.5, 1]
        readonly property int index: val === undefined ? 0 : presets.indexOf(Number(val))
        readonly property bool editing: rules.custom === key || index < 0
        Layout.fillWidth: true
        Layout.minimumWidth: 1
        spacing: 4
        enabled: rules.ready && !!rules.matcher
        Entry {
            id: seconds
            objectName: "time-" + speed.key
            visible: speed.editing
            Accessible.name: speed.title + " in seconds"
            placeholderText: "Seconds"
            text: String(speed.val ?? "")
            color: rules.valid(speed.field, speed.val) ? "#ecf8ff" : "#ff999f"
            onActiveFocusChanged: if (activeFocus) rules.reveal(this)
            onTextEdited: rules.change(speed.key, text)
            onAccepted: if (saveButton.enabled) rules.save(false)
        }
        Note { visible: speed.editing; text: "sec" }
        Choice {
            objectName: "preset-" + speed.key
            title: speed.title
            Layout.fillWidth: !speed.editing
            Layout.preferredWidth: speed.editing ? rules.controlHeight : 182
            labels: [speed.key === "duration" ? "Use Drip speed" : "Use shared speed",
                     "Effect's own speed", "Fast · 0.25 s", "Medium · 0.5 s", "Slow · 1 s", "Custom seconds…"]
            current: speed.editing ? 5 : speed.index
            text: speed.editing ? "" : labels[current]
            onChosen: index => {
                if (speed.key === "duration" && (rules.value("open_duration") !== undefined ||
                        rules.value("close_duration") !== undefined)) rules.separate = true
                if (index === 5) {
                    rules.custom = speed.key
                    seconds.forceActiveFocus()
                    seconds.selectAll()
                } else {
                    if (rules.custom === speed.key) rules.custom = ""
                    rules.change(speed.key, speed.presets[index])
                }
            }
        }
    }
    function reveal(item) {
        if (!item || !form.visible || item.parent === footer) return
        const top = item.mapToItem(form, 0, 0).y
        scroll.contentY = Math.max(0, Math.min(top, Math.max(scroll.contentY, top + item.height - scroll.height)))
    }
    Flickable {
        id: scroll
        objectName: "ruleScroll"
        anchors { top: parent.top; left: parent.left; right: parent.right; bottom: footer.top; bottomMargin: 10 }
        clip: true
        boundsBehavior: Flickable.StopAtBounds
        contentWidth: width
        contentHeight: form.height
        C.ScrollBar.vertical: C.ScrollBar {}
        ColumnLayout {
            id: form
            width: scroll.width
            height: Math.max(implicitHeight, scroll.height)
            spacing: rules.gap
            RowLayout {
                Layout.fillWidth: true
                Note {
                    Layout.fillWidth: true
                    text: "Per-app effects"
                    font.pixelSize: rules.bodySize + 7
                    font.weight: Font.DemiBold
                    color: "#edf8ff"
                }
                Note {
                    text: rules.studio.ridingDeck.title ? "For the " + rules.studio.ridingDeck.title + " Deck" : "For this Deck"
                    color: "#87eae4"
                }
            }
            Note {
                Layout.fillWidth: true
                visible: !rules.names.length && !rules.pattern
                text: "Give an app its own opening and closing effects."
            }
            RowLayout {
                enabled: rules.ready
                spacing: 7
                Action {
                    id: appButton
                    objectName: "selectApp"
                    visible: !rules.pattern
                    enabled: !rules.dirty
                    Layout.fillWidth: true
                    Layout.minimumWidth: 1
                    Accessible.name: "Choose an app. " + text
                    text: rules.activeApp?.name || "Choose an app"
                    contentItem: RowLayout {
                        spacing: 9
                        AppIcon { entry: rules.activeApp }
                        Note {
                            Layout.fillWidth: true
                            text: appButton.text
                            color: "#effaff"
                            font.weight: Font.DemiBold
                            wrapMode: Text.NoWrap
                            elide: Text.ElideRight
                        }
                        Note { text: "▾"; color: "#87eae4"; rightPadding: 7 }
                    }
                    onClicked: appMenu.show("")
                    Keys.onDownPressed: appMenu.show("")
                    Keys.onPressed: event => {
                        if (event.text && event.text.trim() && !(event.modifiers & (Qt.ControlModifier | Qt.AltModifier | Qt.MetaModifier))) {
                            appMenu.show(event.text)
                            event.accepted = true
                        }
                    }
                }
                Entry {
                    id: input
                    objectName: "appPattern"
                    visible: rules.pattern
                    Accessible.name: "App class or title pattern"
                    placeholderText: rules.opt.placeholder || "App class"
                    onTextEdited: rules.studio.mark(rules.studio.page, rules.opt, "")
                    onActiveFocusChanged: if (activeFocus) rules.reveal(this)
                    onAccepted: effects.itemAt(0).focusChoice()
                }
                Action {
                    objectName: "patternMode"
                    text: rules.pattern ? "Choose an app" : "Match by pattern"
                    enabled: !rules.dirty || rules.pattern
                    visible: !rules.existing || rules.pattern || rules.activeApp?.group === "Saved patterns"
                        || !rules.selected.startsWith("class:^")
                    onClicked: {
                        rules.pattern = !rules.pattern
                        if (rules.pattern) {
                            input.text = rules.selected
                            input.forceActiveFocus()
                        } else appButton.forceActiveFocus()
                    }
                }
                Action {
                    text: "+ New rule"
                    visible: rules.existing && !rules.pattern
                    enabled: !rules.dirty
                    onClicked: {
                        rules.beforeNew = rules.selected
                        rules.select("")
                        appButton.forceActiveFocus()
                    }
                }
                Action {
                    text: "Remove rule"
                    visible: rules.existing
                    enabled: !rules.dirty
                    picked: true
                    accent: "#ffa3a4"
                    onClicked: rules.save(true)
                }
            }
            Note {
                Layout.fillWidth: true
                visible: rules.pattern
                text: "First match wins. Use class:REGEX or title:REGEX. A bare regex matches the app class."
            }
            RowLayout {
                Layout.fillWidth: true
                Layout.fillHeight: true
                spacing: rules.gap
                uniformCellSizes: true
                Repeater {
                    id: effects
                    model: ["open", "close"]
                    ColumnLayout {
                        id: effect
                        required property string modelData
                        readonly property string key: modelData
                        readonly property var field: rules.fields.find(f => f.name === key)
                        readonly property var selectedValue: rules.value(key)
                        readonly property var shown: picker.visible && picker.button === menu
                            ? menu.values[choices.currentIndex] : selectedValue
                        readonly property var pool: rules.pool(key)
                        readonly property var members: shown === undefined ? pool?.current || [] : String(shown).split("|")
                        readonly property var sample: pool?.choices?.find(c => c.value === members[0])
                        function focusChoice() { menu.forceActiveFocus(Qt.TabFocusReason) }
                        spacing: 0
                        Layout.fillWidth: true
                        Layout.fillHeight: true
                        Item {
                            Layout.fillWidth: true
                            Layout.fillHeight: true
                            Layout.minimumHeight: 95
                            clip: true
                            Prism { id: pane; anchors.fill: parent; edge: effect.key === "open" ? "#61ebef" : "#ff8c93"; beam: true; picture: true }
                            Image {
                                anchors.fill: parent
                                anchors.margins: pane.clear
                                fillMode: Image.PreserveAspectCrop
                                clip: true
                                source: rules.studio.localUrl(effect.sample?.preview?.image)
                            }
                            Rectangle {
                                anchors { bottom: parent.bottom; left: parent.left; right: parent.right; margins: pane.clear }
                                height: caption.implicitHeight + 12
                                color: "#e0091525"
                                Note {
                                    id: caption
                                    anchors.centerIn: parent
                                    width: parent.width - 20
                                    font.weight: Font.DemiBold
                                    color: effect.key === "open" ? "#95f6ef" : "#ffb7b6"
                                    text: effect.field?.label + "   ·   " + (effect.members.length > 1
                                        ? "Pool of " + effect.members.length : rules.effectLabel(effect.key, effect.members[0] ?? "none"))
                                }
                            }
                        }
                        Choice {
                            id: menu
                            objectName: "effect-" + effect.key
                            enabled: rules.ready && !!rules.matcher
                            title: effect.field?.label || ""
                            readonly property var values: [undefined].concat(effect.field?.choices || [])
                            labels: values.map(v => rules.effectLabel(effect.key, v))
                            current: values.indexOf(effect.selectedValue)
                            text: rules.effectLabel(effect.key, effect.selectedValue)
                            onChosen: index => rules.change(effect.key, values[index])
                        }
                    }
                }
            }
            RowLayout {
                Layout.fillWidth: true
                spacing: rules.gap
                Note { text: "Speed"; font.weight: Font.DemiBold; color: "#ecf8ff" }
                Speed { key: "duration"; title: "Speed" }
                Action {
                    objectName: "differentSpeeds"
                    text: (rules.separate ? "▾  " : "▸  ") + "Different speeds for opening and closing"
                    picked: rules.separate || rules.value("open_duration") !== undefined || rules.value("close_duration") !== undefined
                    enabled: rules.ready && !!rules.matcher
                    onClicked: rules.separate = !rules.separate
                }
            }
            RowLayout {
                Layout.fillWidth: true
                visible: rules.separate
                spacing: rules.gap
                uniformCellSizes: true
                Repeater {
                    model: ["open_duration", "close_duration"]
                    ColumnLayout {
                        required property string modelData
                        readonly property string label: modelData === "open_duration" ? "Opening" : "Closing"
                        Layout.fillWidth: true
                        spacing: 4
                        Note { text: parent.label; font.weight: Font.DemiBold; color: "#ecf8ff" }
                        Speed { key: parent.modelData; title: parent.label }
                    }
                }
            }
            Note {
                Layout.fillWidth: true
                visible: !!text
                color: "#ffb0a4"
                text: rules.problem
            }
        }
    }
    RowLayout {
        id: footer
        anchors { bottom: parent.bottom; left: parent.left; right: parent.right }
        spacing: 7
        Action {
            visible: !!rules.opt.can_unset && !rules.opt.inherited_default
            objectName: "resetRules"
            enabled: rules.ready && !rules.draft
            text: rules.opt.unset_label || "Reset all rules"
            hint: "Reset all app rules for this Deck"
            onClicked: rules.studio.write("unset")
        }
        Note {
            Layout.fillWidth: true
            text: rules.busy ? "Updating…" : rules.draft ? "Not saved" :
                rules.names.length === 1 ? "1 rule" : rules.names.length + " rules"
        }
        Action {
            enabled: rules.ready && (rules.draft || !!rules.studio.history[rules.studio.token])
            text: rules.draft ? "Cancel" : "Undo"
            onClicked: if (!rules.cancelDraft()) rules.studio.revertOption()
        }
        Action {
            id: saveButton
            objectName: "saveRule"
            text: rules.existing && rules.empty ? "Remove rule" : "Save rule"
            primary: true
            enabled: rules.ready && !!rules.matcher && rules.dirty && !rules.invalid && !rules.duplicate
            onClicked: rules.save(false)
        }
    }
}
