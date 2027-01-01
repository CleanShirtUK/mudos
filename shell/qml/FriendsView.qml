import QtQuick
import QtQuick.Effects
import Mudos

// Friends from every network in one list: in a game first, then online, then
// the rest. A opens a friend (chat, invite, join); X shows one network at a
// time. Networks not signed in are listed between who is on and who is not,
// to sign in from here. The selected one is described on the right.
// Used by the Friends space (FriendsTab) and the Friends page (SocialPage).
FocusScope {
    id: view
    property var shell
    property bool compact: false
    property real asideX: listWidth + 48
    property real asideTop: 0
    // Hard-edged: by how they are, each on the network at its end; the networks
    // are the pane beside it (FriendsPane).
    property bool flat: false
    property bool wide: false        // the list takes the whole screen, nothing beside it
    property real listWidth: compact ? width : Math.min(Theme.hubListWidth, width * 0.58)
    signal friendPicked(var friend)
    // No network to list friends from: A signs in.
    readonly property bool signedOut: !!overview.ready && ready.length === 0
    readonly property var hints: (rows.length === 0 ? (signedOut && !compact ? [{ button: "a", text: qsTr("Sign in") }] : [])
        : [{ button: "a", text: selected && selected.kind === "network" && selected.network.state !== "error" ? qsTr("Sign in") : qsTr("Open") }])
          .concat(!flat && ready.length > 1 ? [{ button: "x", text: nextFilterName() }] : [])   // an empty network's too: the way out
          .concat(wide ? [{ button: "b", text: qsTr("Back") }] : [])

    property var overview: ({ networks: [], friends: [], unread: 0, ready: false })
    property string filter: ""           // "" all, else a network id
    readonly property var networks: overview.networks || []
    readonly property var ready: networks.filter(n => n.state === "ready" || n.state === "error")
    readonly property var shown: (overview.friends || []).filter(f => !filter || f.network === filter)
    readonly property var setup: networks.filter(n => n.state === "signedOut" || n.state === "setup")
    // Signed in, but its friends could not be read, and none are known: said, never left out.
    readonly property var missing: networks.filter(n => n.state === "error" && !(overview.friends || []).some(f => f.network === n.id))
    readonly property var selected: list.currentItem ? list.currentItem.entry : null

    function networkName(id) { return Format.providerName(id) }
    function networkColor(id) { return id === "discord" ? "#5865F2" : Theme.providerColor(id) }
    // X goes round the networks; the hint says what the press will show.
    function nextOf() {
        const ids = [""].concat(ready.map(n => n.id))
        return ids[(ids.indexOf(filter) + 1) % ids.length]
    }
    function nextFilterName() { const n = nextOf(); return n ? qsTr("Show %1 only").arg(networkName(n)) : qsTr("Show everyone") }
    function nextFilter() { filter = nextOf() }
    function status(f) {
        if (f.state === "ingame") return qsTr("Playing %1").arg(f.game || qsTr("a game"))
        if (f.state === "online") return f.network === "epic" ? qsTr("Online recently") : qsTr("Online")
        if (f.state === "away") return qsTr("Away")
        return f.lastSeen ? qsTr("Last seen %1").arg(Format.ago(f.lastSeen)) : qsTr("Offline")
    }
    function stateColor(s) { return s === "ingame" ? Theme.good : s === "online" ? Theme.good : s === "away" ? Theme.warn : Theme.textDim }
    function section(s) { return s === "ingame" ? qsTr("Playing") : s === "online" ? qsTr("Online") : s === "away" ? qsTr("Away") : qsTr("Offline") }

    // Rows: Recents (recent conversations), then online/playing friends, sign-in prompts, and offline friends.
    readonly property var rows: {
        const recents = flat ? [] : shown
            .filter(f => (f.lastMessageAt && f.lastMessageAt > 0) || f.unread > 0)
            .slice()
            .sort((a, b) => ((b.lastMessageAt || 0) - (a.lastMessageAt || 0)) || ((b.unread || 0) - (a.unread || 0)))
            .slice(0, 6)
            .map(f => ({ kind: "friend", section: "Recents", recent: true, friend: f }))
        const recentFriends = new Set(recents.map(r => r.friend.key))
        const others = shown.filter(f => !recentFriends.has(f.key))
        const on = others.filter(f => f.state !== "offline").map(f => ({ kind: "friend", section: section(f.state), recent: false, friend: f }))
        const off = others.filter(f => f.state === "offline").map(f => ({ kind: "friend", section: section(f.state), recent: false, friend: f }))
        return recents.concat(on).concat(missing.filter(n => !filter || n.id === filter)
                                                .map(n => ({ kind: "network", section: "Not available now", network: n }))).concat(filter ? setup.filter(n => flat && n.id === filter).map(n => ({ kind: "network", section: "Sign in", network: n })) : setup.map(n => ({ kind: "network", section: "Sign in", network: n }))).concat(off)
    }

    // The list, keyed by friend (or network) (Ui.syncKeys): presence changes
    // move a friend between sections instead of rebuilding the list (no
    // pop-in), and the selection stays on its friend.
    function rowKey(r) { return r.kind === "friend" ? (r.recent ? "recent:" : "friend:") + r.friend.key : "network:" + r.network.id }
    readonly property var rowsByKey: {
        const out = {}
        for (const r of rows) out[rowKey(r)] = r
        return out
    }
    ListModel { id: rowModel }
    // Another network is another list: made anew, from its top.
    property string syncedFilter: ""
    function sync() {
        const keys = rows.map(rowKey)
        if (syncedFilter === filter) { Ui.syncKeys(rowModel, keys); return }
        syncedFilter = filter
        rowModel.clear()
        if (keys.length) rowModel.append(keys.map(key => ({ key: key })))
        list.currentIndex = 0
        list.positionViewAtBeginning()
    }
    onRowsChanged: sync()

    function load() { Backend.call("social.overview", {}, (r, err) => { if (!err) view.overview = r }) }
    function openRow(row) {
        if (!row) return
        if (row.kind === "friend") {
            if (compact || flat) { friendPicked(row.friend); return }
            view.shell.push(Qt.resolvedUrl("FriendPage.qml"), { shell: view.shell, friend: row.friend })
        } else if (compact && row.network.state === "error") {    // signed in: what went wrong
            view.shell.toast(row.network.message || qsTr("Friends could not be read"), "info")
        } else if (compact) {
            view.shell.toast(qsTr("Sign in from %1 when not in a game").arg(Theme.panes ? qsTr("Settings, Accounts") : qsTr("System › Accounts")), "info")
        } else if (row.network.id === "discord")
            view.shell.push(Qt.resolvedUrl("DiscordSignInPage.qml"), { shell: view.shell, network: row.network })
        else if (row.network.id === "fluxer")
            view.shell.push(Qt.resolvedUrl("FluxerSignInPage.qml"), { shell: view.shell, network: row.network })
        else
            view.shell.push(Qt.resolvedUrl("AccountsPage.qml"), { shell: view.shell })
    }

    // Checked more often while on screen (repeat every minute).
    Component.onCompleted: { if (flat && shell && shell.social.ready) overview = shell.social; sync(); load() }
    onVisibleChanged: { Backend.call("social.watch", { on: visible }); if (visible) load() }
    Component.onDestruction: if (visible) Backend.call("social.watch", { on: false })
    Timer { interval: 60000; repeat: true; running: view.visible; triggeredOnStart: true
            onTriggered: Backend.call("social.watch", { on: true }) }
    Connections {
        target: Backend
        function onNotification(method, params) {
            if (method === "social.changed") view.overview = params
        }
    }

    Keys.onPressed: (event) => {
        if (event.key === Buttons.x && !flat) { nextFilter(); event.accepted = true }
        else if (Buttons.is(event, Buttons.a) && rows.length === 0 && signedOut && !compact) {
            view.shell.push(Qt.resolvedUrl("AccountsPage.qml"), { shell: view.shell }); event.accepted = true
        }
    }

    // Beside the list, all there is to know of the friend, a fact a line:
    // the whole of a long message, how they are, and whether you have their game.
    readonly property bool longMessage: !!(selected && selected.friend && selected.recent && String(selected.friend.lastMessagePreview || "").length > 48)
    readonly property var aside: selected && selected.kind === "friend" ? friendDetail(selected.friend) : selected && selected.kind === "network" ? {
        title: networkName(selected.network.id),
        about: selected.network.state === "setup" || selected.network.state === "error" ? selected.network.message
             : selected.network.id === "discord" ? qsTr("Sign in with your phone to see your Discord friends and messages here.")
             : selected.network.id === "fluxer" ? qsTr("Approve the console with a sign-in code from your phone or computer.")
             : qsTr("Sign in to %1 in Accounts to see your friends there.").arg(networkName(selected.network.id))
    } : null

    function friendDetail(f) {
        const playing = f.state === "ingame"
        return {
            title: f.name,
            about: longMessage ? f.lastMessagePreview : "",
            facts: [
                playing ? { label: qsTr("Playing"), value: f.game || qsTr("a game"), tone: "good" }
                        : { label: qsTr("Status"), value: status(f), tone: f.state === "online" ? "good" : f.state === "away" ? "warn" : "" },
                playing && f.gameId ? { label: qsTr("On this console"), value: f.installed ? qsTr("Installed") : qsTr("Owned") } : null,
                { label: qsTr("Friend on"), value: networkName(f.network) },
                f.lastMessageAt ? { label: qsTr("Last message"), value: Format.ago(f.lastMessageAt) } : null,
                f.unread ? { label: qsTr("Unread"), value: Format.number(f.unread) } : null
            ].filter(x => x)
        }
    }

    Backing {   // its rows are a menu: never on the bare wallpaper
        id: backed
        target: list
        padding: 16
        wanted: !view.wide && !view.compact   // in the Guide, the sheet is its panel
        targetHeight: Math.min(list.height, list.contentHeight)
    }
    ListView {
        id: list
        focus: true
        // Inside its panel, whose edge is in line with the page's.
        readonly property int inset: backed.wanted && Theme.boxed ? backed.padding : 0
        x: inset; y: inset
        width: view.listWidth - 2 * inset
        height: parent.height - 2 * inset
        spacing: view.flat ? 4 : 8
        bottomMargin: view.wide ? 112 : 0      // clear of the hints' corner
        clip: true
        model: rowModel
        keyNavigationEnabled: true
        readonly property real stickyHeight: 48
        readonly property real scrollTop: contentY - originY
        readonly property bool hasTopOverflow: scrollTop > 2
        readonly property bool hasBottomOverflow: contentHeight + originY - contentY > height + 2
        readonly property var sectionOffsets: {
            const out = []
            const rs = view.rows
            let y = 0
            let last = null
            for (let i = 0; i < rs.length; i++) {
                const sec = rs[i].section || ""
                const hasHead = i === 0 || sec !== last
                if (hasHead) {
                    if (sec) out.push({ index: i, section: sec, y: y })
                    last = sec
                }
                y += 96 + (hasHead && sec ? 56 : 0) + list.spacing
            }
            return out
        }
        readonly property int activeSectionIdx: {
            const offs = sectionOffsets
            let found = -1
            for (let i = 0; i < offs.length; i++) {
                if (offs[i].y <= scrollTop + 1) found = i
                else break
            }
            return found
        }
        readonly property var pinnedSection: activeSectionIdx >= 0 ? sectionOffsets[activeSectionIdx] : null
        readonly property var nextSection: activeSectionIdx >= 0 && activeSectionIdx + 1 < sectionOffsets.length ? sectionOffsets[activeSectionIdx + 1] : null
        readonly property bool showSticky: !Theme.panes && !!pinnedSection && scrollTop > pinnedSection.y + 1
        readonly property real stickyOffset: (showSticky && nextSection && (nextSection.y - scrollTop) < stickyHeight)
            ? Math.max(-stickyHeight, (nextSection.y - scrollTop) - stickyHeight) : 0
        layer.enabled: (!Theme.panes || Theme.bladed) && (showSticky || hasTopOverflow || hasBottomOverflow)
        layer.effect: MultiEffect {
            maskEnabled: true
            maskSource: listFade
            maskThresholdMin: 0.5
            maskSpreadAtMin: 1.0
        }
        displaced: Transition { enabled: Motion.full; NumberAnimation { properties: "y"; duration: Motion.moveTime; easing.type: Motion.curve } }
        highlightMoveDuration: Theme.fast
        // Liquid: the selection is one lens that flows from friend to friend
        // (FlowLens, as System's menu), not a highlight that blinks across.
        readonly property bool flowing: Theme.gel.material === "liquid"
        highlightFollowsCurrentItem: !flowing
        highlight: flowing ? friendLens : null
        Component {
            id: friendLens
            FlowLens {
                target: list.currentItem
                sub: list.currentItem ? list.currentItem.lensBox : null
                live: list.activeFocus && !!list.currentItem
                z: 0
                slab: Theme.glassy
                radius: Theme.radius
                tint: slab ? Theme.accent : Theme.fade(Theme.accent, 0.38)
                opacity: live ? 1 : 0
            }
        }
        preferredHighlightBegin: Math.max(height * 0.28, stickyHeight + 48)
        preferredHighlightEnd: Math.max(preferredHighlightBegin, height * 0.72)
        highlightRangeMode: ListView.ApplyRange
        keyNavigationWraps: false
        Keys.onPressed: (event) => {
            Sounds.step(list, event, true)
            if (Buttons.is(event, Buttons.a) && view.rows[currentIndex]) { view.openRow(view.rows[currentIndex]); event.accepted = true }
        }

        delegate: Item {
            id: row
            required property string key
            required property int index
            readonly property var modelData: view.rowsByKey[key] || ({ kind: "network", network: ({ id: "" }) })
            readonly property var entry: modelData
            readonly property bool current: ListView.isCurrentItem && list.activeFocus
            readonly property Item lensBox: card
            readonly property var f: modelData.friend || null
            readonly property var prev: index > 0 ? view.rows[index - 1] : null
            // A heading where the section changes: Recents, Playing, Online, Away, Sign in, Offline.
            readonly property string heading: index >= 0 && (!prev || prev.section !== modelData.section) ? (modelData.section || "") : ""
            visible: index >= 0     // never one the list has let go of
            width: list.width - (Theme.panes ? 0 : Theme.focus.offset)
            height: card.height + card.y
            readonly property int headRoom: !heading ? 0 : !view.flat ? 56 : index === 0 ? 44 : 60
            z: current ? 1 : 0
            // Hard-edged: only whole rows, a heading only with its first row.
            opacity: !Theme.panes || view.flat || Ui.fits(y, height, list.contentY, list.height) || list.moving ? 1 : 0

            Text {
                visible: !!row.heading && !(list.showSticky && list.pinnedSection && list.pinnedSection.index === row.index)
                y: !view.flat ? 16 : row.index === 0 ? 0 : 20
                x: 24
                text: row.heading
                color: view.flat ? Theme.textDim : Theme.accentText
                font.family: Theme.labelFont
                font.pixelSize: Theme.textSmall
                font.weight: Theme.panes ? Theme.labelWeight : Theme.headingWeight
                font.capitalization: Theme.labelCaps
                font.letterSpacing: Theme.labelSpacing
            }
            Item {
                id: card
                y: row.headRoom
                width: parent.width
                height: view.flat ? 92 : 96
                ChosenBlock { anchors { fill: parent; rightMargin: Theme.chosenLift } visible: row.current && !list.flowing }
                Rectangle {   // the picture, or the initial on the network's colour
                    id: avatar
                    x: view.flat ? 24 : 16
                    anchors.verticalCenter: parent.verticalCenter
                    width: 64; height: 64
                    radius: Theme.pill(64)
                    color: view.flat ? "#5c8aff" : view.networkColor(row.f ? row.f.network : row.modelData.network.id)
                    clip: true
                    Image {
                        anchors.fill: parent
                        anchors.margins: 6
                        visible: !view.flat && pic.status !== Image.Ready
                        source: "qrc:/qt/qml/Mudos/assets/avatar-placeholder.svg"
                        sourceSize: Qt.size(96, 96)
                        fillMode: Image.PreserveAspectFit
                        opacity: 0.22
                        smooth: true
                    }
                    Text {
                        anchors.centerIn: parent
                        visible: pic.status !== Image.Ready
                        text: row.f ? (row.f.name || "?").slice(0, 1).toUpperCase() : "+"
                        color: view.flat ? Theme.selectedText : "white"
                        font.family: Theme.headingFont
                        font.pixelSize: 30
                        font.weight: Theme.panes ? Theme.labelWeight : Font.Bold
                    }
                    Image {
                        id: pic
                        anchors.fill: parent
                        source: row.f ? row.f.avatar || "" : ""
                        fillMode: Image.PreserveAspectCrop
                        asynchronous: true
                        visible: status === Image.Ready
                    }
                }
                Rectangle {   // presence dot
                    visible: !!row.f && !view.flat
                    x: avatar.x + avatar.width - 18; y: avatar.y + avatar.height - 18
                    width: 20; height: 20; radius: 10
                    color: row.f ? view.stateColor(row.f.state) : "transparent"
                    border.width: 3
                    border.color: Theme.glass
                }
                Column {
                    anchors { left: avatar.right; leftMargin: 24; right: badge.left; rightMargin: 16
                              verticalCenter: parent.verticalCenter }
                    spacing: view.flat ? 0 : 4
                    Text {
                        width: parent.width
                        textFormat: Text.PlainText
                        text: row.f ? row.f.name || "" : view.networkName(row.modelData.network.id)
                        color: row.current ? Theme.selectedText : Theme.text
                        fontSizeMode: Text.HorizontalFit
                        minimumPixelSize: Math.round(Theme.textSmall * 0.8)
                        elide: Text.ElideRight
                        font.family: Theme.headingFont
                        font.pixelSize: Theme.textBody
                        font.weight: Theme.labelWeight
                    }
                    Text {
                        width: parent.width
                        text: row.f
                              ? (row.modelData.recent && row.f.lastMessagePreview
                                 ? row.f.lastMessagePreview
                                 : view.status(row.f))   // (the network is the picture's colour, and on their page)
                              : row.modelData.network.state === "setup" ? qsTr("Needs setup")
                              : row.modelData.network.state === "error" ? qsTr("Friends could not be read") : qsTr("Not signed in")
                        color: row.current ? Theme.selectedText : (row.f && !view.flat && row.f.state === "ingame" ? Theme.good : Theme.textDim)
                        opacity: row.current ? 0.8 : 1
                        elide: Text.ElideRight
                        font.family: Theme.font
                        font.pixelSize: Theme.textSmall
                    }
                }
                Text {   // the network, or what is waiting to be read
                    visible: view.flat
                    anchors { right: parent.right; rightMargin: 24; verticalCenter: parent.verticalCenter }
                    text: !row.f ? "" : row.f.unread > 0 ? qsTr("%1 new").arg(Format.number(row.f.unread)) : view.networkName(row.f.network)
                    color: row.current ? Theme.selectedText : row.f && row.f.unread > 0 ? Theme.text : Theme.textDim
                    font.family: Theme.font
                    font.pixelSize: Theme.textSmall
                }
                Rectangle {   // unread messages
                    id: badge
                    anchors { right: parent.right; rightMargin: 24; verticalCenter: parent.verticalCenter }
                    visible: !view.flat && !!row.f && row.f.unread > 0
                    width: view.flat ? 220 : visible ? Math.max(40, count.implicitWidth + 24) : 0
                    height: 40
                    radius: Theme.corner(20)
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

    EdgeFade {
        id: listFade
        target: list
        topInset: list.showSticky ? Math.max(0, list.stickyHeight + list.stickyOffset) : 0
        topFadeHeight: list.hasTopOverflow ? 38 : 0
        fadeHeight: list.hasBottomOverflow ? 52 : 0
    }
    Item {
        id: pinnedBar
        x: list.x
        y: list.y
        width: list.width
        height: list.stickyHeight
        z: list.z + 2
        visible: list.visible && list.showSticky
        opacity: list.opacity
        clip: true
        Text {
            x: 24
            y: 16 + list.stickyOffset
            text: list.pinnedSection ? list.pinnedSection.section : ""
            color: Theme.accentText
            font.family: Theme.labelFont
            font.pixelSize: Theme.textSmall
            font.weight: Theme.headingWeight
            font.capitalization: Theme.labelCaps
            font.letterSpacing: Theme.labelSpacing
        }
    }

    Loading { id: friendsWait; active: !view.overview.ready && view.rows.length === 0 }
    Column {   // the friends to come: empty rows where the list will be (no pop-in)
        x: list.x
        y: list.y
        width: list.width
        spacing: view.flat ? 4 : 8
        visible: friendsWait.shown
        Repeater {
            model: 5
            Placeholder { width: parent.width; height: view.flat ? 92 : 84; opacity: 1 - index * 0.12 }
        }
    }
    Notice {   // nothing to show
        anchors.centerIn: list
        visible: view.rows.length === 0 && view.overview.ready
        text: view.signedOut ? qsTr("Sign in to Steam or Discord to see your friends.")
            : view.filter ? qsTr("None of your %1 friends are here yet.").arg(view.networkName(view.filter))
            : qsTr("None of your friends are here yet.")
    }

    DetailPanel {
        visible: !view.compact && !view.wide && !!view.aside
        x: view.asideX
        y: view.asideTop
        width: view.width - x
        height: Math.min(view.height, implicitHeight)
        detail: view.aside || {}
    }
}
