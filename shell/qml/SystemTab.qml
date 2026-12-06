import QtQuick
import Mudos

// Console settings, all reachable with the controller.
FocusScope {
    id: tab
    property var shell

    function open(file, props) {
        shell.push(Qt.resolvedUrl(file), Object.assign({ shell: shell }, props || {}))
    }

    Text {
        x: Theme.margin
        y: 150
        text: "System"
        color: Theme.text
        font.family: Theme.displayFont
        font.capitalization: Theme.displayCaps
        font.letterSpacing: Theme.displaySpacing
        font.pixelSize: Theme.textTitle
        font.weight: Font.DemiBold
    }
    MenuList {
        id: menu
        focus: true
        x: Theme.margin
        y: 240
        width: 900
        rowHeight: 96
        items: {
            const running = Backend.jobs.filter(j => j.state === "running" || j.state === "queued").length
            const accounts = Backend.providers.filter(p => p.needsAccount)
            const signedIn = accounts.filter(p => p.account).length
            return [
                { text: "Downloads", detail: running ? running + " active" : "", action: () => tab.open("DownloadsPage.qml") },
                { text: "Manage files from your phone", detail: "", action: () => tab.open("CompanionPage.qml") },
                { text: "Game info & artwork", action: () => tab.open("MetadataPage.qml") },
                { text: "Accounts", detail: signedIn + " of " + accounts.length + " signed in", action: () => tab.open("AccountsPage.qml") },
                { text: "Appearance", detail: ((Themes.available.find(t => t.id === Themes.current) || {}).name || "") + " · " + Theme.currentFlavour.name, action: () => tab.open("AppearancePage.qml") },
                { text: "Controllers", detail: Gamepad.controllers.length + " connected", action: () => tab.open("ControllersPage.qml") },
                { text: "Storage", action: () => tab.open("StoragePage.qml") },
                { text: "Power", action: () => tab.shell.openPowerMenu() },
                { text: "About this console", action: () => tab.open("AboutPage.qml") },
            ]
        }
    }
    HintBar {
        anchors { right: parent.right; bottom: parent.bottom; margins: Theme.margin; bottomMargin: 56 }
        hints: [{ button: "a", text: "Open" }]
    }
}
