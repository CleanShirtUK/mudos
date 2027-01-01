import QtQuick
import Mudos

// Everything you can install with one press, laid out like the Library
// (GameBrowser). Native versions of games you own get a tile of their own
// when any are ready. A source with nothing to list yet says why, with the
// fix on A: sign in, retry, or wait while it updates.
GameBrowser {
    id: tab
    settingsKey: "available"
    availableMode: true

    // Native versions (ports, recompilations) whose game is owned and at
    // hand: one press installs them (and the game, if need be). From ports.ready.
    property var readyPorts: []
    property bool portsLoading: false
    refreshingExtra: portsLoading
    refreshAction: () => {
        if (tab.shell) tab.shell.refreshStores()
        tab.loadReadyPorts()
    }
    function loadReadyPorts() {
        if (portsLoading) return
        portsLoading = true
        Backend.call("ports.ready", {}, (r, err) => {
            tab.portsLoading = false
            if (err) return
            // Kept as a plain JS array (parsed from its text, made here anyway
            // to compare): the reply as it comes is a wrapped QVariantList, and
            // every read of it (the grid's model, at each visit to its chip)
            // converted all its ports again (~40 ms for 815).
            const text = JSON.stringify(r || [])
            if (text !== JSON.stringify(tab.readyPorts)) tab.readyPorts = JSON.parse(text)
        })
    }
    Component.onCompleted: loadReadyPorts()
    onVisibleChanged: if (visible) loadReadyPorts()
    Connections {
        target: Backend
        function onNotification(method, params) {
            if (method === "ports.changed" || method === "romm.indexChanged"
                || (method === "job.changed" && params && params.state === "done")) tab.loadReadyPorts()
        }
    }

    kinds: {
        Backend.providers
        const list = Sources.kinds(true)
        if (tab.readyPorts.length)
            list.splice(tab.flat ? list.length : 1, 0, { key: "ports", id: "", platform: "", name: qsTr("Fan-made PC versions"), ports: true,
                                count: tab.readyPorts.length, covers: tab.readyPorts.slice(0, 3) })
        return list
    }

    // Native versions of games you own, at hand, ready to install; each opens
    // on its own page (PortPage), one press from there.
    pages: [{ key: "downloads", name: qsTr("Downloads"), page: "DownloadsPage.qml" }]
    placeItems: (place) => place.ports ? tab.readyPorts : null
    onItemOpened: (item) => tab.shell.push(Qt.resolvedUrl("PortPage.qml"), Object.assign({ shell: tab.shell, game: item },
        tab.flat ? { zone: "owned", pane: tab.paneFor(tab.shell.pop) } : {}))
    itemFacts: (item) => {
        const p = (item || {}).port || {}
        return [{ icon: "tools", text: p.project ? qsTr("By %1").arg(p.project) : "" }]
            .concat((p.consoles || []).map(c => ({ icon: "gamepad", text: c })),
                    [{ icon: "info", text: p.designation || "" }, { icon: "calendar", text: item && item.year ? String(item.year) : "" }])
    }

    placeState: (place, count) => {
        const p = place.provider
        if (!p) {   // every source at once: nothing owned is known yet
            if (count > 0 || place.ports || tab.narrowed || !tab.shell) return null
            if (tab.shell.signedOut)
                return { text: tab.shell.firstStepLine, detail: qsTr("The games you own then show here, ready to install."),
                         action: tab.shell.firstStep, run: () => tab.shell.takeFirstStep() }
            const mine = Backend.providers.filter(s => s.available && s.needsAccount && s.account)
            if (mine.some(s => s.refreshing)) return { text: qsTr("Looking for your games…"), busy: true }
            const failed = mine.filter(s => s.error)
            if (failed.length && failed.length === mine.length)
                return { text: qsTr("Could not get your games"), detail: failed[0].error, action: qsTr("Retry"),
                         run: () => failed.forEach(s => Busy.run("refresh:" + s.id, "", "library.refresh", { provider: s.id })) }
            // Signed in, and the stores answered: is it all installed, or is there nothing?
            return Backend.games.count === 0 ? { text: qsTr("No games found in your stores yet.") } : null
        }
        if (!p.available)
            return { text: qsTr("%1 is not available on this console yet").arg(p.name), detail: p.reason || "" }
        const signedOut = p.needsAccount && !p.account
        if (signedOut && count === 0)
            return { text: qsTr("Sign in to %1 to see the games you own").arg(p.name),
                     action: qsTr("Sign in"),
                     run: () => tab.shell.push(Qt.resolvedUrl("SignInPage.qml"), { shell: tab.shell, provider: p }) }
        if (count > 0) return null
        if (p.refreshing || Busy.on("refresh:" + p.id)) return { text: qsTr("Checking your %1 games…").arg(p.name), busy: true }
        if (p.error)
            return { text: qsTr("Could not update %1").arg(p.name), detail: p.error,
                     action: qsTr("Retry"), run: () => Busy.run("refresh:" + p.id, "", "library.refresh", { provider: p.id }) }
        return null
    }
}
