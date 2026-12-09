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
    property bool showTitle: true    // off where the layout names the space itself
    property var frameGen: ({})
    property var companion: ({})

    function refresh() {
        Backend.call("framegen.status", {}, (r, err) => { if (!err) tab.frameGen = r })
        Backend.call("companion.status", {}, (r, err) => { if (!err) tab.companion = r })
    }
    onActiveFocusChanged: if (activeFocus) refresh()

    readonly property var active: Backend.jobs.filter(j => j.state === "running" || j.state === "queued")
    readonly property var finished: Backend.jobs.filter(j => j.state === "done" || j.state === "failed")
    readonly property var fgSettings: frameGen.settings || {}

    readonly property var social: tab.shell ? tab.shell.social : ({})
    readonly property var friendsList: social.friends || []
    readonly property var friendsPlaying: friendsList.filter(f => f.state === "ingame")
    readonly property var items: [
        { text: "Friends", icon: "people", subtitle: "Steam, Discord, Epic, GOG",
          detail: social.unread ? social.unread + " new" : tab.shell && tab.shell.friendsOnline ? tab.shell.friendsOnline + " online" : "",
          action: () => tab.shell.openSocial(),
          panel: { title: "Friends",
                   about: "Your friends from every network in one list: who's online and what they're playing. "
                        + "Chat, invite them into your game, or join theirs.",
                   facts: [{ label: "Online", value: String(tab.shell ? tab.shell.friendsOnline : 0) }]
                          .concat(social.unread ? [{ label: "New messages", value: String(social.unread), tone: "good" }] : [])
                          .concat(friendsPlaying.slice(0, 4).map(f => ({ label: f.name, value: f.game }))),
                   note: (social.networks || []).filter(n => n.state !== "ready").map(n => Format.providerName(n.id)).join(", ")
                         ? "Not signed in: " + (social.networks || []).filter(n => n.state !== "ready" && n.state !== "error")
                                                .map(n => Format.providerName(n.id)).join(", ") : "" } },
        { text: "Frame generation", icon: "sparkle", subtitle: "Lossless Scaling",
          detail: !frameGen.settings ? "" : frameGen.reason ? "Needs setting up" : fgSettings.enabled ? "On" : "Per game",
          action: () => tab.shell.push(Qt.resolvedUrl("FrameGenPage.qml"), { shell: tab.shell }),
          panel: { title: "Frame generation",
                   about: "Smoother motion: extra frames generated between the ones a game draws, "
                        + "for any game, native or emulated.",
                   facts: frameGen.reason ? [{ label: "Status", value: "Needs setting up", tone: "warn" }]
                        : !frameGen.settings ? [] : [
                       { label: "Status", value: "Ready", tone: "good" },
                       { label: "For every game", value: fgSettings.enabled ? "On" : "Off, unless a game turns it on" },
                       { label: "Multiplier", value: fgSettings.multiplier + "×" },
                       { label: "Motion quality", value: Math.round(fgSettings.flowScale * 100) + "%" },
                   ],
                   note: frameGen.reason || "Each game's page can turn it on or off for that game." } },
        { text: "Files from your phone", icon: "phone", subtitle: "Inbox",
          detail: (companion.devices || []).length ? (companion.devices.length === 1 ? "1 device" : companion.devices.length + " devices") : "",
          action: () => tab.shell.push(Qt.resolvedUrl("CompanionPage.qml"), { shell: tab.shell }),
          panel: { title: "Files from your phone",
                   about: "Send ROMs, firmware and keys from a phone or laptop on the same network, "
                        + "and type long keys there instead of here.",
                   facts: companion.running ? [
                       { label: "Address", value: (companion.url || "").replace(/^https?:\/\//, "").replace(/\/$/, "") },
                       { label: "Paired devices", value: String((companion.devices || []).length) },
                   ] : [{ label: "Status", value: "Not running", tone: "bad" }],
                   qr: companion.running ? companion.url : "",
                   qrCaption: "Scan with your phone's camera. Open this tool to pair a new device." } },
        { text: "Downloads", icon: "download",
          detail: active.length ? active.length + " active" : "",
          action: () => tab.shell.push(Qt.resolvedUrl("DownloadsPage.qml"), { shell: tab.shell }),
          panel: { title: "Downloads",
                   about: active.length ? "Installing now, and waiting their turn." : "Nothing is installing.",
                   facts: active.map(j => ({ label: j.title,
                                             value: j.state === "queued" ? "Waiting"
                                                  : (j.progress >= 0 ? Math.round(j.progress * 100) + "%" : j.stage || "…") }))
                          .concat(finished.slice(-4).reverse().map(j => ({
                              label: j.title, value: j.state === "done" ? "Done" : "Failed",
                              tone: j.state === "done" ? "good" : "bad" }))),
                   note: active.length ? "" : "Games you install from Available show their progress here." } },
    ]

    Text {
        visible: tab.showTitle
        x: Theme.margin
        y: tab.topInset
        text: "Tools"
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
        y: tab.topInset + (tab.showTitle ? 90 : 0)
        width: Theme.hubListWidth
        rowHeight: 104
        height: parent.height - y - 150
        items: tab.items
    }
    DetailPanel {
        id: panel
        anchors { left: menu.right; leftMargin: 48; right: parent.right; rightMargin: Theme.margin; top: menu.top }
        // As tall as what it says, at least as tall as the list, never past the hints.
        height: Math.min(parent.height - menu.y - 150, Math.max(implicitHeight, menu.contentHeight))
        detail: (tab.items[menu.currentIndex] || {}).panel || {}
    }
    HintBar {
        anchors { right: parent.right; bottom: parent.bottom; margins: Theme.margin
                  rightMargin: tab.footer > 0 ? 6 : Theme.margin; bottomMargin: tab.footer > 0 ? (tab.footer - height) / 2 : 56 }
        hints: [{ button: "a", text: "Open" }]
    }
}
