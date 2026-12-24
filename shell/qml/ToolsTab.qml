import QtQuick
import Mudos

// Applications and utilities that are not games: the list on the left, the
// selected tool's state on the right. Add a tool by adding an entry to `items`.
FocusScope {
    id: tab
    property var shell
    property real topInset: 150      // room for the layout's own bar
    // A footer band the layout draws at the bottom of this space (Blades):
    // the content stops above it and the hints sit in it, with no fade.
    property real footer: 0
    property bool showTitle: true
    readonly property real side: footer > 0 ? 6 : Theme.margin   // from the edges    // off where the layout names the space itself
    property var frameGen: ({})
    property var companion: ({})

    function refresh() {
        Backend.call("framegen.status", {}, (r, err) => { if (!err) tab.frameGen = r })
        Backend.call("companion.status", {}, (r, err) => { if (!err) tab.companion = r })
    }
    onActiveFocusChanged: if (activeFocus) refresh()

    readonly property var active: Backend.jobs.filter(j => j.state === "running" || j.state === "queued")
    readonly property var finished: Backend.jobs.filter(j => j.state === "done" || j.state === "failed")

    readonly property var items: [
        { id: "framegen", text: qsTr("Frame generation"), icon: "sparkle",
          detail: !frameGen.settings ? "" : frameGen.reason ? qsTr("Needs setting up") : "",
          action: () => tab.shell.push(Qt.resolvedUrl("FrameGenPage.qml"), { shell: tab.shell }),
          panel: { title: qsTr("Frame generation"),
                   about: qsTr("Makes slow games look smoother by drawing extra frames between the real ones. Turn it on for a game from that game's page."),
                   note: frameGen.reason || "" } },
        { text: qsTr("Files from phone or computer"), icon: "phone",
          detail: (companion.devices || []).length ? (companion.devices.length === 1 ? qsTr("1 device") : qsTr("%1 devices").arg(Format.number(companion.devices.length))) : "",
          action: () => tab.shell.push(Qt.resolvedUrl("CompanionPage.qml"), { shell: tab.shell }),
          panel: { title: qsTr("Files from phone or computer"),
                   about: qsTr("Send game files to the console from a phone or computer on the same network, and type long passwords there instead of here."),
                   facts: companion.running ? [
                       { label: qsTr("Address"), value: (companion.url || "").replace(/^https?:\/\//, "").replace(/\/$/, "") },
                   ] : companion.running === false ? [{ label: qsTr("Status"), value: qsTr("Not running"), tone: "bad" }] : [],
                   qr: companion.running ? companion.url : "",
                   qrCaption: qsTr("Scan this with a phone. For a computer, open this page to get a code.") } },
        { text: qsTr("Downloads"), icon: "download",
          detail: active.length ? qsTr("%1 active").arg(Format.number(active.length)) : "",
          action: () => tab.shell.push(Qt.resolvedUrl("DownloadsPage.qml"), { shell: tab.shell }),
          panel: { title: qsTr("Downloads"),
                   about: active.length ? "" : qsTr("Nothing is installing."),
                   facts: active.map(j => ({ label: j.title,
                                             value: j.state === "queued" ? qsTr("Waiting")
                                                  : (j.progress >= 0 ? qsTr("%1%").arg(Format.number(j.progress * 100)) : j.stage || "…") }))
                          .concat(finished.slice(-4).reverse().map(j => ({
                              label: j.title, value: j.state === "done" ? qsTr("Done") : qsTr("Failed"),
                              tone: j.state === "done" ? "" : "bad" }))) } },
    ]

    Text {
        visible: tab.showTitle
        x: tab.side
        y: tab.topInset
        text: qsTr("Tools")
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
        x: tab.side
        y: tab.topInset + (tab.showTitle ? 90 : 0)
        // Narrower where the layout leaves less room (Blades), so the panel keeps some.
        width: Math.min(Theme.hubListWidth, Math.round((tab.width - 2 * tab.side - 48) * 0.6))
        rowHeight: 104
        height: parent.height - y - 150
        items: tab.items
    }
    DetailPanel {
        id: panel
        anchors { left: menu.right; leftMargin: 48; right: parent.right; rightMargin: tab.side; top: menu.top }
        // As tall as what it says, at least as tall as the list, never past the hints.
        height: Math.min(parent.height - menu.y - 150, Math.max(implicitHeight, menu.contentHeight))
        detail: (tab.items[menu.currentIndex] || {}).panel || {}
    }
    HintBar {
        pill: tab.footer <= 0
        anchors { right: parent.right; bottom: parent.bottom; margins: Theme.margin
                  rightMargin: tab.footer > 0 ? 6 : Theme.margin; bottomMargin: tab.footer > 0 ? (tab.footer - height) / 2 : 48 }
        hints: [{ button: "a", text: qsTr("Open") }]
    }
}
