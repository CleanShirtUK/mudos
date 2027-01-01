import QtQuick
import QtQuick.Controls
import Mudos

SubPage {
    id: page
    // Hard-edged, one list: what to show of them, then the mods.
    zone: "installed"
    function openTab(index) {
        if (index === 1) { level = "manage"; menu.currentIndex = 0; call("status", {}) }
        else find("", index ? categories[index - 2] : null)
    }
    function startSearch() {
        initialBrowse = false
        homeKey = "search"
        typed = search
        keyboard.visible = true
        keyboard.forceActiveFocus()
    }
    Keys.onPressed: event => {
        if (Theme.panes && !keyboard.visible && event.key === Buttons.y) { startSearch(); event.accepted = true }
    }
    title: Theme.panes ? qsTr("Mods") : level === "manage" ? qsTr("Manage mods") : level === "home" ? qsTr("Mod store")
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
        if (level === "home" || Theme.panes) return false
        returnHome()
        return true
    }
    StackView.onActivated: menu.forceActiveFocus()
    hints: keyboard.visible ? [] : [{ button: "a", text: qsTr("Select") }].concat(Theme.panes ? [{ button: "y", text: qsTr("Search") }] : [], [{ button: "b", text: qsTr("Back") }])
    aside: (level !== "home" && (menu.items[menu.currentIndex] || {}).panel) || ({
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
            if (initialBrowse && level === "home" && (categories.length <= 1 || Theme.panes) && !busy) {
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

    property bool browsing: false
    property int asked: 0        // an answer to an earlier question is not shown
    function find(query, selectedCategory) {
        if (busy && !browsing) return
        busy = false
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
        browsing = true
        const ask = ++asked
        catalogueError = ""
        Backend.call("mods.cataloguePage", { gameId: gameId, query: search, source: source, cursor: cursor,
                                            category: category ? category.id : "" }, (result, error) => {
            if (typeof page === "undefined" || !page || ask !== asked) return
            browsing = false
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

    property string installing: ""     // asked for; its download is about to show
    function install(mod, update) {
        const go = (file, name) => confirm.ask(qsTr("%1 %2?").arg(update ? qsTr("Update") : qsTr("Install")).arg(mod.name),
            name || (mod.source === "Steam Workshop" ? qsTr("It is also added to your Steam Workshop subscriptions.")
                   : mod.source === "Fusion Fix" ? qsTr("Applies Fusion Fix to this game when you play.")
                   : qsTr("Any other mods it needs are installed too.")), update ? qsTr("Update") : qsTr("Install"), () => {
                page.installing = mod.id
                Backend.call("mods.installPackage", { gameId: gameId, package: mod.id, fileId: file }, (result, error) => {
                    page.installing = ""
                    if (error) page.shell.toast(error, "bad")
                })
            }, false)
        if (!mod.chooseFile) { go("", ""); return }
        page.installing = mod.id
        Backend.call("mods.files", { gameId: gameId, package: mod.id }, (files, error) => {
            page.installing = ""
            if (error || !files || !files.length) { page.shell.toast(error || qsTr("This mod can't be used here."), "bad"); return }
            downloads.title = qsTr("Choose a download")
            downloads.rows = files.map(file => ({ label: file.name, value: [file.version, Format.bytes(file.size)].filter(Boolean).join(", "),
                                                  action: () => go(file.id, file.name) }))
            downloads.show()
        })
    }
    function uninstall(mod) {
        const workshop = mod.kind === "workshop"
        confirm.ask(qsTr("Remove %1?").arg(mod.name), workshop ? qsTr("It is also removed from your Steam Workshop subscriptions.") : "", qsTr("Remove"),
                    () => workshop ? page.call("removeWorkshop", { modId: mod.id }) : page.edit(mod.id, "remove"))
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
        items: {
            const rows = []
            if (Theme.panes) {
                rows.push({ key: "show", text: qsTr("Show"), panel: {
                    about: page.level === "manage" ? qsTr("To add a mod file of your own, put it in Games, Inbox, Mods.") : "",
                    options: [{ text: qsTr("All mods"), value: "all" }, { text: qsTr("Installed"), value: "manage", detail: page.profileError ? "" : Format.number(page.profile.mods.length) }]
                        .concat(page.categories.map(c => ({ text: c.name, value: c.id, detail: c.count ? Format.number(c.count) : "" }))),
                    current: page.level === "manage" ? "manage" : page.category ? page.category.id : page.search ? "" : "all",
                    pick: v => page.openTab(v === "all" ? 0 : v === "manage" ? 1 : 2 + page.categories.findIndex(c => c.id === v)) },
                    value: page.level !== "manage" && page.search ? qsTr("Search: %1").arg(page.search) : undefined })
                if (!page.profile.canApply) rows.push({ key: "missing", text: qsTr("Mods can't be used: bubblewrap, which Mudos needs for them, is missing."), enabled: false })
                if (page.download) rows.push({ key: "cancel", text: qsTr("Cancel download"), value: page.download.stage || "",
                    busy: Busy.text("job:" + page.download.id), action: () => page.shell.cancelDownload(confirm, page.download) })
                if (page.level === "home") { rows.push({ text: qsTr("Looking for mods…"), enabled: false }); return rows }
            }
            if (page.level === "home") {
                rows.push({ key: "search", text: qsTr("Search mods"), enabled: !page.busy, action: () => page.startSearch() })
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
                    rows.push({ key: cat.id, text: cat.name,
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
                        // Said only where it is not simply there to install.
                        const status = incompatible ? qsTr("Can't be used here")
                                     : unknown ? qsTr("May not work")
                                     : ready ? (current.enabled ? qsTr("Installed") : qsTr("Installed, off"))
                                     : current ? qsTr("Update available") : ""
                        const author = mod.author && mod.version ? qsTr("By %1, version %2").arg(mod.author).arg(mod.version)
                            : mod.author ? qsTr("By %1").arg(mod.author) : mod.version ? qsTr("Version %1").arg(mod.version) : ""
                        const picture = mod.thumbnail || (mod.screenshots || [])[0] || ""
                        if (Theme.panes) {
                            rows.push({ key: mod.id, text: mod.name, value: status, about: author, busy: page.installing === mod.id ? qsTr("Starting the download…") : "",
                                        panel: { banner: true, image: picture, options:
                                            (incompatible || ready ? [] : [{ text: current ? qsTr("Update") : qsTr("Install"), enabled: !page.download && !page.busy, action: () => page.install(mod, !!current) }])
                                            .concat(current ? [{ text: qsTr("Uninstall"), action: () => page.uninstall(current) }] : []) } })
                            continue
                        }
                        rows.push({ key: mod.id, text: mod.name,
                                    panel: { title: mod.name, banner: true,
                                             about: author, image: picture,
                                             facts: status ? [{ label: qsTr("Status"), value: status, tone: incompatible ? "warn" : "" }] : [] },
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
            if (!Theme.panes) rows.push({ text: qsTr("Find more mods"), enabled: !page.busy,
                        action: () => page.returnHome() })
            if (page.profileError)
                rows.push({ text: qsTr("Could not read your installed mods"), subtitle: page.profileError,
                            enabled: !page.busy, action: () => page.call("status", {}) })
            for (let i = 0; i < page.profile.mods.length; ++i) {
                const mod = page.profile.mods[i]
                rows.push({
                    text: mod.name,
                    busy: page.changing === mod.id ? page.changeText : "",
                    panel: { title: mod.name, current: mod.kind === "workshop" ? undefined : !!mod.enabled, pick: () => page.edit(mod.id, "toggle"),
                             about: page.profile.mods.length > 1 ? qsTr("When two mods change the same thing, the lower one wins.") : "",
                             options: (mod.kind === "workshop" ? [] : [{ text: qsTr("On"), value: true }, { text: qsTr("Off"), value: false }])
                                 .concat(i > 0 && mod.kind !== "workshop" ? [{ text: qsTr("Move up"), action: () => page.edit(mod.id, "earlier") }] : [],
                                         i + 1 < page.profile.mods.length && mod.kind !== "workshop" ? [{ text: qsTr("Move down"), action: () => page.edit(mod.id, "later") }] : [],
                                         [{ text: qsTr("Remove"), action: () => page.uninstall(mod) }]) }
                })
            }
            if (page.profile.archives.length) rows.push({ heading: qsTr("Files you added") })
            for (const archive of page.profile.archives) {
                rows.push({
                    text: archive, panel: { title: archive, about: qsTr("Installs this file as a mod.") }, busy: page.changing === archive ? qsTr("Installing…") : "", enabled: !page.busy,
                    action: () => page.call("import", { archive: archive })
                })
            }
            rows.push({ text: page.busy ? qsTr("Working…") : qsTr("Refresh"),
                        enabled: !page.busy, action: () => page.call("status", {}) })
            return rows
        }
    }
    Whole {
        id: over
        dims: keyboard.visible
        Rectangle {
            visible: keyboard.visible
            z: 90
            anchors { horizontalCenter: parent.horizontalCenter; bottom: keyboard.top; bottomMargin: 20 - keyboard.height * (1 - keyboard.scale) }
            width: Math.min(parent.width, 1100)
            height: 70
            radius: Theme.pill(70)
            color: Theme.background
            border.color: Theme.hard ? Theme.text : Theme.accent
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
            visible: false
            z: 90
            anchors { horizontalCenter: parent.horizontalCenter; bottom: parent.bottom; bottomMargin: 40 }
            scale: Math.min(1, over.width / width)
            transformOrigin: Item.Bottom
            function close() { visible = false; menu.forceActiveFocus() }
            onTyped: text => page.typed += text
            onBackspace: page.typed = page.typed.slice(0, -1)
            onClosed: close()
            onEnter: { close(); page.find(page.typed, null) }
        }
    }
    OptionsSheet { id: downloads; parent: page; anchors.fill: parent; returnFocus: menu }
    ConfirmDialog { id: confirm; parent: page; anchors.fill: parent; returnFocus: menu }
}
