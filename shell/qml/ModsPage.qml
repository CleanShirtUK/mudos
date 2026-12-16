import QtQuick
import Mudos

SubPage {
    id: page
    title: qsTr("Mods")
    property string gameId: ""
    property string gameTitle: ""
    property var profile: ({ mods: [], archives: [], canApply: true })
    property bool busy: false
    property bool browsing: false
    property string search: ""
    property string typed: ""
    property var packages: []
    property bool pendingInstallRefresh: false
    readonly property var download: shell.jobFor("mods:" + gameId)
    onBack: () => {
        if (!browsing) return false
        browsing = false
        return true
    }
    hints: [{ button: "a", text: qsTr("Select") }, { button: "b", text: qsTr("Back") }]
    aside: (browsing && (menu.items[menu.currentIndex] || {}).panel) || ({
        title: page.gameTitle,
        about: qsTr("Put a ZIP in Inbox/Mods with paths relative to the game folder. Enable an imported mod to use it on the next launch."),
        note: !page.profile.canApply ? qsTr("Bubblewrap is required to apply mods.")
              : qsTr("When mods replace the same file, the one lower in the list takes priority.")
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
        Backend.call("mods.catalogue", { gameId: page.gameId, query: query }, (result, error) => {
            if (error) page.shell.toast(error, "bad")
            else page.packages = result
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
        const action = mod.installed ? qsTr("Update") : qsTr("Install")
        confirm.ask(qsTr("%1 %2?").arg(action).arg(mod.name),
            qsTr("Downloads and enables this mod and any required mods."), action, () => {
                Backend.call("mods.installPackage", { gameId: page.gameId, package: mod.id }, (result, error) => {
                    if (error) page.shell.toast(error, "bad")
                })
            }, false)
    }

    Component.onCompleted: call("status", {})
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
                if (page.download) rows.push({ text: qsTr("Cancel download"), subtitle: page.download.stage,
                    action: () => Backend.call("jobs.cancel", { jobId: page.download.id }) })
                for (const mod of page.packages) {
                    const ready = mod.installed && mod.version === mod.installed
                    rows.push({ text: mod.name, subtitle: mod.author,
                                detail: ready ? qsTr("Installed") : mod.installed ? qsTr("Update") : qsTr("Install"),
                                enabled: !page.busy && !page.download && !ready,
                                panel: { title: mod.name, about: mod.description,
                                         facts: [{ label: qsTr("Version"), value: mod.version }] },
                                action: () => page.install(mod) })
                }
                if (!page.busy && !page.packages.length)
                    rows.push({ text: qsTr("No results"), enabled: false })
                return rows
            }
            if (page.profile.hasCatalogue) rows.push({ text: qsTr("Browse mods"), enabled: !page.busy,
                action: () => { page.browsing = true; page.find("") } })
            for (let i = 0; i < page.profile.mods.length; ++i) {
                const mod = page.profile.mods[i]
                rows.push({
                    text: mod.name,
                    detail: mod.enabled ? qsTr("Enabled") : qsTr("Disabled"),
                    enabled: !page.busy,
                    action: () => {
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
                                qsTr("The archive remains in Inbox/Mods."), qsTr("Remove"),
                                () => page.edit(mod.id, "remove"))
                        }])
                        options.show()
                    }
                })
            }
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
