import QtQuick
import Mudos

SubPage {
    id: page
    title: browsing ? qsTr("Mod store") : qsTr("Manage mods")
    property string gameId: ""
    property string gameTitle: ""
    property var profile: ({ mods: [], archives: [], canApply: true })
    property bool busy: false
    property bool browsing: true
    property string search: ""
    property string typed: ""
    property var packages: []
    property string catalogueError: ""
    property bool pendingInstallRefresh: false
    readonly property var download: shell.jobFor("mods:" + gameId)
    onBack: () => {
        if (browsing) return false
        browsing = true
        return true
    }
    hints: [{ button: "a", text: qsTr("Select") }, { button: "b", text: qsTr("Back") }]
    aside: (browsing && (menu.items[menu.currentIndex] || {}).panel) || ({
        title: page.gameTitle,
        about: browsing ? "" : qsTr("Put a compatible mod file in Inbox/Mods. Enable an imported mod to use it on the next launch."),
        note: !page.profile.canApply ? qsTr("Bubblewrap is required to apply mods.")
              : browsing ? "" : qsTr("When mods replace the same file, the one lower in the list takes priority.")
    })
    asideMinHeight: menu.contentHeight

    function call(method, args, after) {
        if (busy) return
        busy = true
        Backend.call("mods." + method, Object.assign({ gameId: gameId }, args), (result, error) => {
            if (error) page.shell.toast(error, "bad")
            else page.profile = result
            busy = false
            if (after) after()
            refreshAfterInstall()
        })
    }

    function edit(modId, action) {
        call("edit", { modId: modId, action: action })
    }

    function find(query) {
        if (busy) return
        search = query
        busy = true
        catalogueError = ""
        Backend.call("mods.catalogue", { gameId: page.gameId, query: query }, (result, error) => {
            page.catalogueError = error || ""
            page.packages = error ? [] : result
            busy = false
            refreshAfterInstall()
        })
    }

    function refreshAfterInstall() {
        if (busy || !pendingInstallRefresh) return
        pendingInstallRefresh = false
        call("status", {}, () => {
            if (browsing) find(search)
        })
    }

    function install(mod) {
        if (!mod.chooseFile) {
            confirmInstall(mod, "", "")
            return
        }
        busy = true
        Backend.call("mods.files", { gameId: gameId, package: mod.id }, (files, error) => {
            busy = false
            if (error || !files.length) {
                shell.toast(error || qsTr("This mod has no compatible downloads."), "bad")
            } else {
                options.title = qsTr("Choose a download")
                options.rows = files.map(file => ({
                    label: file.name,
                    action: () => page.confirmInstall(mod, file.id, file.name)
                }))
                options.show()
            }
            refreshAfterInstall()
        })
    }

    function confirmInstall(mod, fileId, fileName) {
        const action = mod.installed ? qsTr("Update") : qsTr("Install")
        const detail = fileName || (mod.source === "Steam Workshop" ? qsTr("Installs and subscribes to this Workshop item.")
                                     : qsTr("Downloads and enables this mod and any required mods."))
        confirm.ask(qsTr("%1 %2?").arg(action).arg(mod.name), detail, action, () => {
            Backend.call("mods.installPackage", { gameId: page.gameId, package: mod.id, fileId: fileId }, (result, error) => {
                if (error) page.shell.toast(error, "bad")
            })
        }, false)
    }

    Component.onCompleted: call("status", {}, () => find(""))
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
            if (page.browsing) {
                rows.push({ text: qsTr("Search mods"), subtitle: page.search,
                            enabled: !page.busy, action: () => {
                                page.typed = page.search
                                keyboard.visible = true
                                keyboard.forceActiveFocus()
                            } })
                rows.push({ text: qsTr("Manage installed mods"), enabled: !page.busy,
                            action: () => { page.browsing = false; page.call("status", {}) } })
                if (page.download) rows.push({ text: qsTr("Cancel download"), subtitle: page.download.stage,
                    action: () => Backend.call("jobs.cancel", { jobId: page.download.id }) })
                for (const mod of page.packages) {
                    const ready = mod.installed && (mod.chooseFile || !mod.version || mod.version === mod.installed)
                    rows.push({ text: mod.name, subtitle: [mod.author, mod.source].filter(Boolean).join(" · "),
                                detail: ready ? qsTr("Installed") : mod.chooseFile ? qsTr("Choose file")
                                        : mod.installed ? qsTr("Update") : qsTr("Install"),
                                enabled: !page.busy && !page.download && (!ready || mod.chooseFile),
                                panel: { title: mod.name, about: mod.description,
                                         facts: mod.version ? [{ label: qsTr("Version"), value: mod.version }] : [] },
                                action: () => page.install(mod) })
                }
                if (page.busy && !page.packages.length)
                    rows.push({ text: qsTr("Looking for mods…"), enabled: false })
                else if (page.catalogueError)
                    rows.push({ text: qsTr("Retry catalogue"), subtitle: page.catalogueError,
                                action: () => page.find(page.search) })
                else if (!page.packages.length)
                    rows.push({ text: page.search ? qsTr("No results") : qsTr("No catalogue mods found for this game"),
                                enabled: false })
                return rows
            }
            rows.push({ text: qsTr("Mod store"), enabled: !page.busy,
                        action: () => { page.browsing = true; page.find(page.search) } })
            for (let i = 0; i < page.profile.mods.length; ++i) {
                const mod = page.profile.mods[i]
                rows.push({
                    text: mod.name,
                    detail: mod.enabled ? qsTr("Enabled") : qsTr("Disabled"),
                    enabled: !page.busy,
                    action: () => {
                        if (mod.kind === "workshop") {
                            confirm.ask(qsTr("Remove %1?").arg(mod.name), qsTr("Unsubscribes and removes the Workshop download."),
                                qsTr("Remove"), () => page.call("removeWorkshop", { modId: mod.id }))
                            return
                        }
                        options.title = mod.name
                        options.rows = [{
                            label: mod.enabled ? qsTr("Disable") : qsTr("Enable"),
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
            if (page.profile.archives.length) rows.push({ text: qsTr("Import from Inbox"), enabled: false })
            for (const archive of page.profile.archives) {
                rows.push({
                    text: archive, detail: qsTr("Import"), enabled: !page.busy,
                    action: () => page.call("import", { archive: archive })
                })
            }
            rows.push({ text: page.busy ? qsTr("Working…") : qsTr("Refresh"),
                        enabled: !page.busy, action: () => page.call("status", {}) })
            return rows
        }
    }
    Rectangle {
        visible: keyboard.visible
        z: 5
        anchors { horizontalCenter: parent.horizontalCenter; bottom: keyboard.top }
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
        visible: false
        z: 5
        anchors { horizontalCenter: parent.horizontalCenter; bottom: parent.bottom }
        scale: Math.min(1, page.width / width)
        transformOrigin: Item.Bottom
        function close() { visible = false; menu.forceActiveFocus() }
        onTyped: text => page.typed += text
        onBackspace: page.typed = page.typed.slice(0, -1)
        onClosed: close()
        onEnter: { close(); page.find(page.typed) }
    }
    OptionsSheet { id: options; anchors.fill: parent; returnFocus: menu }
    ConfirmDialog { id: confirm; anchors.fill: parent; returnFocus: menu }
}
