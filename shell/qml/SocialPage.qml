import QtQuick
import Mudos

// Friends from every network in one list: in a game first, then online, then
// the rest. A opens a friend (chat, invite, join); X shows one network at a
// time. Networks not signed in are listed last, to sign in from here.
SubPage {
    id: page
    title: "Friends"
    hints: [{ button: "a", text: "Open" }, { button: "x", text: filterName() }, { button: "b", text: "Back" }]

    property var overview: ({ networks: [], friends: [], unread: 0, ready: false })
    property string filter: ""           // "" all, else a network id
    readonly property var networks: overview.networks || []
    readonly property var ready: networks.filter(n => n.state === "ready" || n.state === "error")
    readonly property var shown: (overview.friends || []).filter(f => !filter || f.network === filter)
    readonly property var setup: networks.filter(n => n.state === "signedOut" || n.state === "setup")
    readonly property var selected: list.currentItem ? list.currentItem.entry : null

    function networkName(id) { return Format.providerName(id) }
    function networkColor(id) { return id === "discord" ? "#5865F2" : Theme.providerColor(id) }
    function filterName() { return filter ? "Show: " + networkName(filter) : "Show: everyone" }
    function nextFilter() {
        const ids = [""].concat(ready.map(n => n.id))
        filter = ids[(ids.indexOf(filter) + 1) % ids.length]
    }
    function status(f) {
        if (f.state === "ingame") return "Playing " + (f.game || "a game")
        if (f.state === "online") return f.network === "epic" ? "Online recently" : "Online"
        if (f.state === "away") return "Away"
        return f.lastSeen ? "Last seen " + Format.ago(f.lastSeen) : "Offline"
    }
    function stateColor(s) { return s === "ingame" ? Theme.good : s === "online" ? Theme.accent : s === "away" ? Theme.warn : Theme.textDim }
    function section(s) { return s === "ingame" ? "Playing" : s === "online" ? "Online" : s === "away" ? "Away" : "Offline" }

    // Rows: friends, then a row per network to sign in to.
    // Sign-in rows go between the friends who are on and those who are not.
    readonly property var rows: {
        const on = shown.filter(f => f.state !== "offline").map(f => ({ kind: "friend", friend: f }))
        const off = shown.filter(f => f.state === "offline").map(f => ({ kind: "friend", friend: f }))
        return on.concat(filter ? [] : setup.map(n => ({ kind: "network", network: n }))).concat(off)
    }

    function load() { Backend.call("social.overview", {}, (r, err) => { if (!err) page.overview = r }) }
    function openRow(row) {
        if (!row) return
        if (row.kind === "friend")
            shell.push(Qt.resolvedUrl("FriendPage.qml"), { shell: shell, friend: row.friend })
        else if (row.network.id === "discord")
            shell.push(Qt.resolvedUrl("DiscordSignInPage.qml"), { shell: shell, network: row.network })
        else
            shell.push(Qt.resolvedUrl("AccountsPage.qml"), { shell: shell })
    }

    Component.onCompleted: { load(); Backend.call("social.watch", { on: true }) }
    Component.onDestruction: Backend.call("social.watch", { on: false })
    Timer { interval: 60000; repeat: true; running: true; onTriggered: Backend.call("social.watch", { on: true }) }
    Connections {
        target: Backend
        function onNotification(method, params) {
            if (method === "social.changed") page.overview = params
        }
    }

    Keys.onPressed: (event) => {
        if (Buttons.is(event, Buttons.x)) { nextFilter(); event.accepted = true }
    }

    aside: selected && selected.kind === "friend" ? {
        title: selected.friend.name,
        about: status(selected.friend) + " on " + networkName(selected.friend.network) + "."
            + (selected.friend.unread ? "\n" + selected.friend.unread + (selected.friend.unread === 1 ? " new message." : " new messages.") : ""),
        facts: [{ label: "Network", value: networkName(selected.friend.network) }]
            .concat(selected.friend.game ? [{ label: "Game", value: selected.friend.game,
                                              tone: selected.friend.installed ? "good" : "" }] : [])
            .concat(selected.friend.game && selected.friend.gameId
                    ? [{ label: "You", value: selected.friend.installed ? "Installed" : "Own it" }] : [])
    } : selected && selected.kind === "network" ? {
        title: networkName(selected.network.id),
        about: selected.network.state === "setup" ? selected.network.message
             : selected.network.id === "discord" ? "Sign in with your phone to see your Discord friends and messages here."
             : "Sign in to " + networkName(selected.network.id) + " in Accounts to see your friends there."
    } : null

    ListView {
        id: list
        focus: true
        width: page.listWidth
        height: parent.height
        clip: true
        spacing: 6
        model: page.rows
        keyNavigationEnabled: true
        highlightMoveDuration: Theme.fast
        preferredHighlightBegin: height * 0.3
        preferredHighlightEnd: height * 0.7
        highlightRangeMode: ListView.ApplyRange
        Keys.onPressed: (event) => {
            if (Buttons.is(event, Buttons.a)) { page.openRow(page.rows[currentIndex]); event.accepted = true }
        }

        delegate: Item {
            id: row
            required property var modelData
            required property int index
            readonly property var entry: modelData
            readonly property bool current: ListView.isCurrentItem && list.activeFocus
            readonly property var f: modelData.friend || null
            readonly property var prev: index > 0 ? page.rows[index - 1] : null
            // A heading where the state changes: Playing, Online, Offline, Sign in.
            readonly property string heading: modelData.kind === "network"
                ? (prev && prev.kind === "network" ? "" : "Sign in")
                : (!prev || prev.kind !== "friend" || prev.friend.state !== f.state ? page.section(f.state) : "")
            width: list.width
            height: 96 + (heading ? 56 : 0)

            Text {
                visible: !!row.heading
                y: 14
                x: 28
                text: row.heading
                color: Theme.textDim
                font.family: Theme.font
                font.pixelSize: Theme.textSmall
                font.capitalization: Font.AllUppercase
                font.letterSpacing: 2
            }
            Item {
                id: card
                y: row.heading ? 56 : 0
                width: parent.width
                height: 96
                Gel { anchors.fill: parent; radius: Theme.radius; visible: row.current; tint: Theme.accent }

                Rectangle {   // the picture, or the initial on the network's colour
                    id: avatar
                    x: 20
                    anchors.verticalCenter: parent.verticalCenter
                    width: 64; height: 64
                    radius: Theme.pill(64)
                    color: page.networkColor(row.f ? row.f.network : row.modelData.network.id)
                    clip: true
                    Text {
                        anchors.centerIn: parent
                        visible: pic.status !== Image.Ready
                        text: row.f ? row.f.name.slice(0, 1).toUpperCase() : "+"
                        color: "white"
                        font.family: Theme.font
                        font.pixelSize: 30
                        font.bold: true
                    }
                    Image {
                        id: pic
                        anchors.fill: parent
                        source: row.f ? row.f.avatar : ""
                        fillMode: Image.PreserveAspectCrop
                        asynchronous: true
                        visible: status === Image.Ready
                    }
                }
                Rectangle {   // presence dot
                    visible: !!row.f
                    x: avatar.x + avatar.width - 18; y: avatar.y + avatar.height - 18
                    width: 20; height: 20; radius: 10
                    color: row.f ? page.stateColor(row.f.state) : "transparent"
                    border.width: 3
                    border.color: Theme.glass
                }
                Column {
                    anchors { left: avatar.right; leftMargin: 22; right: badge.left; rightMargin: 16
                              verticalCenter: parent.verticalCenter }
                    spacing: 4
                    Text {
                        width: parent.width
                        text: row.f ? row.f.name : page.networkName(row.modelData.network.id)
                        color: row.current ? Theme.selectedText : Theme.text
                        elide: Text.ElideRight
                        font.family: Theme.font
                        font.pixelSize: Theme.textBody
                    }
                    Text {
                        width: parent.width
                        text: row.f ? page.status(row.f) + " · " + page.networkName(row.f.network)
                              : row.modelData.network.state === "setup" ? "Needs setup" : "Not signed in"
                        color: row.current ? Theme.selectedText : (row.f && row.f.state === "ingame" ? Theme.good : Theme.textDim)
                        opacity: row.current ? 0.8 : 1
                        elide: Text.ElideRight
                        font.family: Theme.font
                        font.pixelSize: Theme.textSmall
                    }
                }
                Rectangle {   // unread messages
                    id: badge
                    anchors { right: parent.right; rightMargin: 24; verticalCenter: parent.verticalCenter }
                    visible: !!row.f && row.f.unread > 0
                    width: visible ? Math.max(40, count.implicitWidth + 24) : 0
                    height: 40
                    radius: 20
                    color: Theme.accent
                    Text {
                        id: count
                        anchors.centerIn: parent
                        text: row.f ? String(row.f.unread) : ""
                        color: Theme.selectedText
                        font.family: Theme.font
                        font.pixelSize: Theme.textSmall
                        font.bold: true
                    }
                }
            }
        }
    }

    Column {   // nothing to show yet
        anchors.centerIn: list
        spacing: 20
        visible: page.rows.length === 0
        BusyDots { anchors.horizontalCenter: parent.horizontalCenter; visible: !page.overview.ready }
        Text {
            text: page.overview.ready ? "No friends to show." : "Finding your friends…"
            color: Theme.textDim
            font.family: Theme.font
            font.pixelSize: Theme.textBody
        }
    }
}
