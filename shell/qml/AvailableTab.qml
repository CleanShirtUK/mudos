import QtQuick
import Mudos

// Everything you can install with one press, laid out like the Library: a
// row of sources (all, each PC store, then each system, newest first) over
// a grid of what each has left to install. Native versions of games you own
// get a chip of their own when any are ready. A source with nothing to list
// yet says why, with the fix on A: sign in, retry, or wait while it updates.
GameBrowser {
    id: tab
    settingsKey: "available"
    availableMode: true

    // Native versions (ports, recompilations) whose game is owned and at
    // hand: one press installs them (and the game, if need be). From ports.ready.
    property var readyPorts: []
    property bool portsLoading: false
    function loadReadyPorts() {
        if (portsLoading) return
        portsLoading = true
        Backend.call("ports.ready", {}, (r, err) => {
            tab.portsLoading = false
            if (err) return
            const next = r || []
            if (JSON.stringify(next) !== JSON.stringify(tab.readyPorts)) tab.readyPorts = next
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

    chips: {
        Backend.providers
        const list = Sources.availableChips()
        if (tab.readyPorts.length)
            list.splice(1, 0, { key: "ports", id: "", platform: "", name: qsTr("Native versions"), ports: true })
        return list
    }

    chipState: (chip, count) => {
        if (chip.ports) {
            const n = tab.readyPorts.length
            return { text: n === 1 ? qsTr("A native version of a game you own is ready")
                                   : qsTr("Native versions of %1 games you own are ready").arg(Format.number(n)),
                     detail: qsTr("Often sharper and smoother than the original. One press installs it, and the game too if needed."),
                     action: qsTr("Browse"),
                     run: () => tab.shell.push(Qt.resolvedUrl("PortsBrowsePage.qml"), { shell: tab.shell, ports: tab.readyPorts }) }
        }
        const p = chip.provider
        if (!p) return null
        if (!p.available)
            return { text: qsTr("%1 is not available on this console yet").arg(p.name), detail: p.reason || "" }
        const signedOut = p.needsAccount && !p.account
        if (signedOut && count === 0)
            return { text: qsTr("Sign in to %1 to see the games you own").arg(p.name),
                     action: qsTr("Sign in"),
                     run: () => tab.shell.push(Qt.resolvedUrl("SignInPage.qml"), { shell: tab.shell, provider: p }) }
        if (count > 0) return null
        if (p.refreshing) return { text: qsTr("Checking your %1 library…").arg(p.name), busy: true }
        if (p.error)
            return { text: qsTr("Could not update %1").arg(p.name), detail: p.error,
                     action: qsTr("Retry"), run: () => Backend.call("library.refresh", { provider: p.id }) }
        return null
    }
}
