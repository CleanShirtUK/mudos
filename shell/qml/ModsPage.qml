import QtQuick
import QtQuick.Controls
import Mudos

SubPage {
    id: page
    title: level === "manage" ? qsTr("Manage mods") : level === "home" ? qsTr("Mod store")
         : search ? qsTr("Search: %1").arg(search) : category ? category.name : qsTr("All mods")
    property string gameId: ""
    property string gameTitle: ""
    property var profile: ({ mods: [], archives: [], canApply: true })
    property bool busy: false
    property string level: "home"
    property string homeKey: "all"
    property var category: null
    property var categories: []
    property bool loadingCategories: true
    property bool initialBrowse: true
    property string search: ""
    property string typed: ""
    property var catalogues: []
    property string catalogueError: ""
    property bool pendingInstallRefresh: false
    readonly property var download: shell.jobFor("mods:" + gameId)
    onBack: () => {
        if (level === "home") return false
        returnHome()
        return true
    }
    StackView.onActivated: menu.forceActiveFocus()
    hints: keyboard.visible ? [] : [{ button: "a", text: qsTr("Select") }, { button: "b", text: qsTr("Back") }]
    aside: (level === "list" && (menu.items[menu.currentIndex] || {}).panel) || ({
        title: page.gameTitle,
        about: level === "manage" ? qsTr("A mod that is on is used the next time you play. To add a mod file of your own, put it in Games, Inbox, Mods.")
             : qsTr("Mods are extras made by players: new looks, maps, sounds and fixes."),
        note: !page.profile.canApply ? qsTr("Mods can't be used: bubblewrap, which Mudos needs for them, is missing.")
              : level === "manage" ? qsTr("When two mods change the same thing, the lower one wins.") : ""
    })
    asideMinHeight: menu.contentHeight

    function returnHome() {
        level = "home"
        const at = menu.items.findIndex(row => row.key === homeKey)
        menu.currentIndex = Math.max(0, at)
        menu.positionViewAtIndex(menu.currentIndex, ListView.Contain)
        menu.forceActiveFocus()
    }

    function sourceName(source) {
        return ({ fusionfix: qsTr("Fusion Fix"), gamebanana: qsTr("GameBanana"), thunderstore: qsTr("Thunderstore"), workshop: qsTr("Steam Workshop") })[source] || source
    }

    function loadCategories() {
        Backend.call("mods.categories", { gameId: gameId }, (result, error) => {
            if (typeof page === "undefined" || !page) return   // left meanwhile
            loadingCategories = false
            categories = result || []
            if (initialBrowse && level === "home" && categories.length <= 1 && !busy) {
                homeKey = "all"
                find("", null)
            }
            initialBrowse = false
        })
    }

    // What is changing (a mod's id, an archive or the method), for its row to say.
    property string changing: ""
    property string profileError: ""        // the installed mods could not be read
    readonly property string changeText: busy && changing ? qsTr("Working…") : ""
    function call(method, args, after) {
        if (busy) return
        busy = true
        changing = args.modId || args.archive || method
        Backend.call("mods." + method, Object.assign({ gameId: gameId }, args), (result, error) => {
            if (error) page.shell.toast(error, "bad")
            else page.profile = result
            if (method === "status") page.profileError = error || ""
            busy = false
            changing = ""
            if (after) after()
            refreshAfterInstall()
        })
    }

    function edit(modId, action) {
        call("edit", { modId: modId, action: action })
    }

    function find(query, selectedCategory) {
        if (busy) return
        initialBrowse = false
        search = query.trim().slice(0, 160)
        category = selectedCategory || null
        catalogues = []
        level = "list"
        menu.currentIndex = 0
        menu.positionViewAtBeginning()
        loadCatalogue("", "")
    }

    function loadCatalogue(source, cursor) {
        if (busy) return
        busy = true
        catalogueError = ""
        Backend.call("mods.cataloguePage", { gameId: gameId, query: search, source: source, cursor: cursor,
                                            category: category ? category.id : "" }, (result, error) => {
            if (!source) {
                catalogueError = error || ""
                catalogues = result || []
            } else {
                catalogues = catalogues.map(current => {
                    if (current.id !== source) return current
                    const next = error ? { state: "unavailable", message: error } : result[0]
                    if (!next || next.state === "unavailable")
                        return Object.assign({}, current, next || { state: "unavailable" }, { items: current.items, retryCursor: cursor })
                    const known = new Set(current.items.map(mod => mod.id))
                    return Object.assign({}, next, { items: current.items.concat(next.items.filter(mod => !known.has(mod.id))) })
                })
            }
            busy = false
            refreshAfterInstall()
        })
    }

    function refreshAfterInstall() {
        if (busy || !pendingInstallRefresh) return
        pendingInstallRefresh = false
        call("status", {})
    }

    Component.onCompleted: call("status", {}, () => loadCategories())
    Connections {
        target: Backend
        function onNotification(method, params) {
            if (method === "job.changed" && params.gameId === "mods:" + page.gameId && params.state === "done") {
                page.pendingInstallRefresh = true
                page.refreshAfterInstall()
            }
        }
    }
    MenuList {
        id: menu
        width: page.listWidth
        height: parent.height
        focus: true
        rowHeight: 88
        items: {
            const rows = []
            if (page.level === "home") {
                rows.push({ key: "search", text: qsTr("Search mods"), subtitle: page.search,
                            enabled: !page.busy, action: () => {
                                page.initialBrowse = false
                                page.homeKey = "search"
                                page.typed = page.search
                                keyboard.visible = true
                                keyboard.forceActiveFocus()
                            } })
                rows.push({ key: "all", text: qsTr("All mods"), enabled: !page.busy,
                            action: () => { page.homeKey = "all"; page.find("", null) } })
                rows.push({ key: "manage", text: qsTr("Manage installed mods"), enabled: !page.busy,
                            detail: page.profileError ? "" : Format.number(page.profile.mods.length), action: () => {
                                page.initialBrowse = false
                                page.homeKey = "manage"
                                page.level = "manage"
                                menu.currentIndex = 0
                                page.call("status", {})
                            } })
                if (page.download) rows.push({ key: "cancel", text: qsTr("Cancel download"), subtitle: page.download.stage,
                    busy: Busy.text("job:" + page.download.id),
                    action: () => page.shell.cancelDownload(confirm, page.download) })
                if (page.categories.length) rows.push({ heading: qsTr("Mod types") })
                for (const cat of page.categories) {
                    rows.push({ key: cat.id, text: cat.name, subtitle: page.sourceName(cat.source),
                                detail: cat.count !== null && cat.count !== undefined ? Format.number(cat.count) : "",
                                enabled: !page.busy, action: () => { page.homeKey = cat.id; page.find("", cat) } })
                }
                if (page.loadingCategories) rows.push({ text: qsTr("Looking for mod types…"), enabled: false })
                return rows
            }
            if (page.level === "list") {
                const installed = new Map(page.profile.mods.map(mod => [mod.source, mod]))
                let hasItems = false
                for (const catalogue of page.catalogues) {
                    for (const mod of catalogue.items) {
                        hasItems = true
                        const current = installed.get(mod.id)
                        const ready = current && (mod.chooseFile || !mod.version || mod.version === current.version)
                        const incompatible = mod.compatibility === "incompatible"
                        const unknown = mod.compatibility === "unknown"
                        const status = incompatible ? qsTr("Can't be used here")
                                     : unknown ? qsTr("May not work")
                                     : ready ? (current.enabled ? qsTr("Installed") : qsTr("Installed, off"))
                                     : current ? qsTr("Update available")
                                     : mod.chooseFile ? qsTr("Choose file") : qsTr("Install")
                        const facts = [
                            { label: qsTr("Author"), value: mod.author },
                            { label: qsTr("Category"), value: mod.category },
                            { label: qsTr("Source"), value: mod.source },
                            { label: qsTr("Version"), value: mod.version },
                            { label: qsTr("Status"), value: status, tone: incompatible ? "warn" : ready ? "good" : "" }
                        ].filter(fact => !!fact.value)
                        rows.push({ key: mod.id, text: mod.name, subtitle: [mod.author, mod.source].filter(Boolean).join(", "),
                                    detail: status, enabled: !page.busy,
                                    panel: { title: mod.name, about: mod.description || qsTr("No description available."),
                                             image: mod.thumbnail || (mod.screenshots || [])[0] || "", facts: facts, compact: true },
                                    action: () => page.shell.push(Qt.resolvedUrl("ModDetailPage.qml"), {
                                        shell: page.shell, storePage: page, mod: mod
                                    }) })
                    }
                    if (catalogue.state === "unavailable") {
                        rows.push({ text: qsTr("%1 is not answering").arg(catalogue.name),
                                    subtitle: catalogue.message || qsTr("Try again"),
                                    enabled: !page.busy,
                                    action: () => page.loadCatalogue(catalogue.id, catalogue.retryCursor || "") })
                    } else if (catalogue.nextCursor) {
                        rows.push({ text: qsTr("Load more from %1").arg(catalogue.name),
                                    enabled: !page.busy,
                                    action: () => page.loadCatalogue(catalogue.id, catalogue.nextCursor) })
                    }
                }
                if (page.busy && !page.catalogues.length)
                    rows.push({ text: qsTr("Looking for mods…"), enabled: false })
                else if (page.catalogueError)
                    rows.push({ text: qsTr("Try again"), subtitle: page.catalogueError,
                                action: () => page.find(page.search, page.category) })
                else if (page.catalogues.length && page.catalogues.every(catalogue => catalogue.state === "unmapped"))
                    rows.push({ text: qsTr("No mods can be found for this game"), enabled: false })
                else if (page.catalogues.length && !hasItems
                         && !page.catalogues.some(catalogue => catalogue.nextCursor || catalogue.state === "unavailable"))
                    rows.push({ text: page.search ? qsTr("No results") : qsTr("No mods found for this game"),
                                enabled: false })
                return rows
            }
            rows.push({ text: qsTr("Find more mods"), enabled: !page.busy,
                        action: () => page.returnHome() })
            if (page.profileError)
                rows.push({ text: qsTr("Could not read your installed mods"), subtitle: page.profileError,
                            enabled: !page.busy, action: () => page.call("status", {}) })
            for (let i = 0; i < page.profile.mods.length; ++i) {
                const mod = page.profile.mods[i]
                rows.push({
                    text: mod.name,
                    detail: mod.enabled ? qsTr("On") : qsTr("Off"), busy: page.changing === mod.id ? page.changeText : "",
                    enabled: !page.busy,
                    action: () => {
                        if (mod.kind === "workshop") {
                            confirm.ask(qsTr("Remove %1?").arg(mod.name), qsTr("It is also removed from your Steam Workshop subscriptions."),
                                qsTr("Remove"), () => page.call("removeWorkshop", { modId: mod.id }))
                            return
                        }
                        options.title = mod.name
                        options.rows = [{
                            label: mod.enabled ? qsTr("Turn off") : qsTr("Turn on"),
                            action: () => page.edit(mod.id, "toggle")
                        }].concat(i > 0 ? [{
                            label: qsTr("Move up"), action: () => page.edit(mod.id, "earlier")
                        }] : []).concat(i + 1 < page.profile.mods.length ? [{
                            label: qsTr("Move down"), action: () => page.edit(mod.id, "later")
                        }] : []).concat([{
                            label: qsTr("Remove"),
                            action: () => confirm.ask(qsTr("Remove %1?").arg(mod.name),
                                "", qsTr("Remove"),
                                () => page.edit(mod.id, "remove"))
                        }])
                        options.show()
                    }
                })
            }
            if (page.profile.archives.length) rows.push({ heading: qsTr("Files you added") })
            for (const archive of page.profile.archives) {
                rows.push({
                    text: archive, detail: qsTr("Install"), busy: page.changing === archive ? qsTr("Installing…") : "", enabled: !page.busy,
                    action: () => page.call("import", { archive: archive })
                })
            }
            rows.push({ text: page.busy ? qsTr("Working…") : qsTr("Refresh"),
                        enabled: !page.busy, action: () => page.call("status", {}) })
            return rows
        }
    }
    Rectangle {   // over the whole page, its side panel too
        parent: page
        visible: keyboard.visible
        z: 89
        anchors.fill: parent
        color: Theme.scrim
    }
    Rectangle {
        parent: page
        visible: keyboard.visible
        z: 90
        anchors { horizontalCenter: parent.horizontalCenter; bottom: keyboard.top; bottomMargin: 20 - keyboard.height * (1 - keyboard.scale) }
        width: Math.min(parent.width, 1100)
        height: 70
        radius: Theme.pill(70)
        color: Theme.background
        border.color: Theme.accent
        Text {
            anchors { fill: parent; margins: 20 }
            text: page.typed || qsTr("Search mods")
            color: Theme.text
            font.pixelSize: Theme.textBody
            font.family: Theme.font
            verticalAlignment: Text.AlignVCenter
            elide: Text.ElideLeft
        }
    }
    OnScreenKeyboard {
        id: keyboard
        parent: page
        visible: false
        z: 90
        anchors { horizontalCenter: parent.horizontalCenter; bottom: parent.bottom; bottomMargin: 40 }
        scale: Math.min(1, page.width / width)
        transformOrigin: Item.Bottom
        function close() { visible = false; menu.forceActiveFocus() }
        onTyped: text => page.typed += text
        onBackspace: page.typed = page.typed.slice(0, -1)
        onClosed: close()
        onEnter: { close(); page.find(page.typed, null) }
    }
    OptionsSheet { id: options; parent: page; anchors.fill: parent; returnFocus: menu }
    ConfirmDialog { id: confirm; parent: page; anchors.fill: parent; returnFocus: menu }
}
