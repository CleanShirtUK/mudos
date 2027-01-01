import QtQuick
import QtQuick.Effects
import Mudos

// One friend: the conversation on the right, what to do on the left. Reply
// opens the on-screen keyboard; quick replies send in one press. Invite asks
// them into the game running now; Join starts the game they are playing.
SubPage {
    id: page
    property var friend: ({})
    property bool embedded: false
    readonly property color messageText: Theme.text
    readonly property color messageDim: Theme.textDim
    signal backRequested()
    bare: embedded
    zone: "friends"
    // Hard-edged (FriendsPane): the conversation, its replies in lines under it.
    readonly property bool flat: Theme.panes
    onBack: function() {
        if (keyboard.visible) { keyboard.close(); return true }
        if (embedded) { backRequested(); return true }
        return false
    }
    property var messages: []
    property string error: ""
    property bool loaded: false
    property bool typing: false
    property string draft: ""
    readonly property var running: shell && shell.runningGame && shell.runningGame.title ? shell.runningGame : null
    readonly property bool canChat: !!friend.canChat
    title: friend.name || qsTr("Friend")
    hints: keyboard.visible ? [{ button: "a", text: qsTr("Type") }, { button: "y", text: qsTr("Space") }, { button: "start", text: qsTr("Send") }, { button: "b", text: qsTr("Close") }]
                            : actions.items.length ? [{ button: "a", text: qsTr("Select") }, { button: "b", text: qsTr("Back") }]
                            : [{ button: "b", text: qsTr("Back") }]
    function status(f) {
        if (f.state === "ingame") return qsTr("Playing %1").arg(f.game || qsTr("a game"))
        if (f.state === "online") return f.network === "epic" ? qsTr("Online recently") : qsTr("Online")
        if (f.state === "away") return qsTr("Away")
        return f.lastSeen ? qsTr("Last seen %1").arg(Format.ago(f.lastSeen)) : qsTr("Offline")
    }

    readonly property var quick: [qsTr("Want to play?"), qsTr("On my way"), qsTr("Give me 5 minutes"), qsTr("GG!"), qsTr("Can't right now")]

    property int messageCount: 0
    // A message still on its way: "" or what it says.
    readonly property var sending: Object.keys(Busy.active).filter(n => n.startsWith("message:" + friend.key + ":")).map(n => Busy.about(n))
    function send(text) {
        text = (text || "").trim()
        if (!text) return
        // Each message is its own: one on its way never holds up the next.
        const name = "message:" + friend.key + ":" + (++messageCount)
        Busy.run(name, qsTr("Sending…"), "social.send", { key: friend.key, text: text }, null,
                 { about: text, failed: err => page.shell.toast(qsTr("Not sent: %1").arg(err), "bad") })
    }
    // ---- what was said, here and on any other device ----
    property bool more: false          // there are older ones to ask for
    property string keeps: ""          // how far back the service goes, in words
    property int wanted: 50            // how many of the newest are asked for
    property bool fetching: false      // older ones
    function same(a, b) {
        if (a.id && b.id) return a.id === b.id
        return !!a.mine === !!b.mine && a.text === b.text && Math.abs((a.time || 0) - (b.time || 0)) < 15
    }
    // Two tellings of one conversation into one: none twice, in order. One sent
    // from here and the service's own copy of it are the same message.
    function merged(old, got) {
        const left = old.slice(), out = []
        for (const m of got) {
            const i = left.findIndex(o => page.same(o, m))
            if (i >= 0) left.splice(i, 1)
            out.push(m)
        }
        return out.concat(left).map((m, i) => ({ m: m, i: i })).sort((a, b) => (a.m.time || 0) - (b.m.time || 0) || a.i - b.i).map(x => x.m)
    }
    // At the end it stays at the end; further back, what is being read stays
    // where it is, whatever comes in above or below it.
    function show(list) {
        if (list.length === messages.length && list.every((m, i) => page.same(m, messages[i]))) return
        const end = thread.atYEnd || !messages.length, top = Math.max(0, thread.indexAt(10, thread.contentY + 20))
        const held = messages[top], row = thread.itemAtIndex(top), off = row ? thread.contentY - row.y : 0
        messages = list
        Qt.callLater(() => {
            const at = held ? list.findIndex(m => page.same(m, held)) : -1
            if (end || at < 0) { thread.positionViewAtEnd(); return }
            thread.positionViewAtIndex(at, ListView.Beginning)
            thread.contentY = Math.max(thread.originY, Math.min(thread.originY + thread.contentHeight - thread.height, thread.contentY + off))
        })
    }
    function add(msg) { if (msg && msg.text) show(merged(messages, messages.some(m => page.same(m, msg)) ? [] : [msg])) }
    function took(r) {
        const got = Array.prototype.slice.call(r.messages || [])
        page.error = messages.length || got.length ? "" : r.error || ""
        if (r.error) return
        page.more = !!r.more
        page.keeps = r.keeps || ""
        show(merged(messages, got))
    }
    // The next lot back; false if there is none.
    function older() {
        if (fetching) return true
        if (!more) return false
        const ask = wanted + 50, had = messages.length
        fetching = true
        Backend.call("social.history", { key: friend.key, limit: ask }, (r, err) => {
            if (!page) return
            page.fetching = false
            if (err || r.error) { page.shell.toast(qsTr("Could not load older messages: %1").arg(err || r.error), "bad"); return }
            page.wanted = ask
            page.took(r)
            if (page.messages.length === had) page.more = false      // no more than before: that was all
        })
        return true
    }

    Component.onCompleted: Backend.call("social.open", { key: friend.key }, (r, err) => {
        page.loaded = true
        if (err) { page.error = err; return }
        if (r.friend && r.friend.key) page.friend = r.friend
        page.took(r)
    })
    Component.onDestruction: Backend.call("social.close", {})
    Connections {
        target: Backend
        function onNotification(method, params) {
            if (method === "social.message" && params.key === page.friend.key) { page.typing = false; page.add(params.message) }
            else if (method === "social.typing" && params.key === page.friend.key) { page.typing = true; typingOff.restart() }
            else if (method === "social.changed") {
                const f = (params.friends || []).find(x => x.key === page.friend.key)
                if (f) page.friend = f
            }
        }
    }
    Timer { id: typingOff; interval: 8000; onTriggered: page.typing = false }
    // Lightweight reconciliation poll while this chat is on screen so incoming
    // messages always appear live even if a provider stream buffers or reconnects.
    Timer {
        id: livePoll
        interval: 2500
        repeat: true
        running: page.visible && page.loaded && page.canChat && !!page.friend.key
        onTriggered: {
            Backend.call("social.history", { key: page.friend.key }, (r, err) => {
                if (!page || err || !r) return
                // (Whether there are older ones is known from the longest look back.)
                page.took(Object.assign({}, r, { more: page.wanted > 50 ? page.more : r.more }))
            })
        }
    }

    // Its panel is as wide as the list under it, its words in line with the rows'.
    readonly property int pad: Theme.boxed ? Theme.inset : 0
    Backing { quiet: true; wanted: !page.flat; target: who; padding: page.pad }
    Row {   // who
        id: who
        visible: !page.flat
        x: page.pad
        y: page.pad
        width: actions.width - 2 * x
        spacing: 24
        Rectangle {
            width: 96; height: 96
            radius: Theme.pill(96)
            color: page.friend.network === "discord" ? "#5865F2" : Theme.providerColor(page.friend.network)
            clip: true
            Image {
                anchors.fill: parent
                anchors.margins: 10
                visible: pic.status !== Image.Ready
                source: "qrc:/qt/qml/Mudos/assets/avatar-placeholder.svg"
                sourceSize: Qt.size(128, 128)
                fillMode: Image.PreserveAspectFit
                opacity: 0.22
                smooth: true
            }
            Text {
                anchors.centerIn: parent
                visible: pic.status !== Image.Ready
                text: (page.friend.name || "?").slice(0, 1).toUpperCase()
                color: "white"
                font.family: Theme.font
                font.pixelSize: 44
                font.bold: true
            }
            Image { id: pic; anchors.fill: parent; source: page.friend.avatar || ""; fillMode: Image.PreserveAspectCrop; asynchronous: true }
        }
        Column {
            anchors.verticalCenter: parent.verticalCenter
            width: parent.width - 120
            spacing: 6
            Text {
                width: parent.width
                text: page.friend.name || ""
                color: page.messageText
                fontSizeMode: Text.HorizontalFit
                minimumPixelSize: Math.round(Theme.textSmall * 0.8)
                elide: Text.ElideRight
                font.family: Theme.font
                font.pixelSize: Theme.textLarge
            }
            Facts {
                width: parent.width
                ink: Theme.textDim
                glyph: ink
                items: [{ icon: page.friend.state === "ingame" ? "gamepad" : "user", text: page.status(page.friend), tone: page.friend.state === "ingame" ? "good" : "" },
                        { icon: "chat", text: Format.providerName(page.friend.network) }]
            }
        }
    }

    MenuList {
        id: actions
        visible: !page.flat
        focus: !page.flat && !keyboard.visible
        y: who.height + 2 * page.pad + (page.pad ? 24 : 36)
        width: page.listWidth * 0.8
        height: parent.height - y
        rowHeight: Theme.row
        items: page.replies
    }
    readonly property var replies: [
            page.canChat ? { text: qsTr("Reply"), detail: page.sending.some(t => !page.quick.includes(t)) ? qsTr("Sending…") : "", action: () => { keyboard.visible = true; keyboard.forceActiveFocus() } } : null,
            page.running && page.friend.canInvite
                ? { text: qsTr("Invite to %1").arg(page.running.title), busy: Busy.text("invite:" + page.friend.key), action: () =>
                    Busy.run("invite:" + page.friend.key, qsTr("Inviting %1…").arg(page.friend.name), "social.invite", { key: page.friend.key },
                             () => page.shell.toast(qsTr("Invited %1").arg(page.friend.name), "good")) } : null,
            page.friend.state === "ingame" && page.friend.game
                ? { text: (page.flat ? qsTr("Join %1") : qsTr("Join: %1")).arg(page.friend.game),
                    detail: Theme.panes || page.friend.installed ? "" : page.friend.gameId ? qsTr("Not installed") : qsTr("Not owned"),
                    enabled: !!page.friend.installed && !page.running,
                    busy: Busy.text("join"),
                    action: () => Busy.run("join", qsTr("Starting %1…").arg(page.friend.game), "social.join", { key: page.friend.key }, () =>
                        page.shell.toast("Starting " + page.friend.game + ". Join " + page.friend.name
                                         + " from the game's friends or invite screen.", "good"),
                        { limit: 180000, recheck: finish => page.shell.recheckRunning(finish) }) } : null
        ].concat(page.canChat ? page.quick.map(q => ({ text: "“" + q + "”",
                                                          busy: page.sending.includes(q) ? qsTr("Sending…") : "", action: () => page.send(q) })) : [])
         .filter(x => x)
    ButtonFlow {
        id: answers
        visible: page.flat && !keyboard.visible
        focus: page.flat && !keyboard.visible
        x: 24
        y: (Theme.bladed ? parent.height - 8 : 724) - height
        width: parent.width - 2 * x + 16
        // Reply and what it says at a press first, then the game.
        items: page.flat ? page.replies.filter(r => r.text[0] === "“" || r.text === qsTr("Reply")).concat(page.replies.filter(r => r.text[0] !== "“" && r.text !== qsTr("Reply"))) : []
        Keys.onUpPressed: event => {   // between its lines; then back through what was said, then the bar
            if (across(-1) >= 0) { event.accepted = false; return }
            if (thread.atYBeginning) { event.accepted = !event.isAutoRepeat && page.older(); return }
            thread.contentY = Math.max(thread.originY, thread.contentY - thread.height * 0.6)
        }
        Keys.onDownPressed: event => {
            if (across(1) >= 0) { event.accepted = false; return }
            if (!thread.atYEnd) thread.contentY = Math.min(thread.originY + thread.contentHeight - thread.height, thread.contentY + thread.height * 0.6)
            else if (!event.isAutoRepeat) Sounds.play("edge")
        }
        Keys.priority: Keys.AfterItem
    }

    // ---- the conversation ----
    Item {
        id: pane
        x: page.flat ? 24 : actions.width + 48
        width: page.flat ? parent.width - 48 : parent.width - x
        height: keyboard.visible ? parent.height - keyboard.height - 24 : page.flat ? answers.y - 24 : parent.height
        Glass { visible: !page.flat; anchors.fill: parent; radius: Theme.radiusLarge; quiet: true }

        ListView {
            id: thread
            anchors { fill: parent; margins: page.flat ? 0 : 32; bottomMargin: draftBox.visible ? draftBox.height + 40 : page.flat ? 0 : 32 }
            spacing: 14
            clip: true
            layer.enabled: !page.flat && (thread.contentY - thread.originY > 2) || (thread.contentHeight + thread.originY - thread.contentY > thread.height + 2)
            layer.effect: MultiEffect {
                maskEnabled: true
                maskSource: threadFade
                maskThresholdMin: 0.5
                maskSpreadAtMin: 1.0
            }
            model: page.messages
            cacheBuffer: 2000
            onMovementEnded: if (atYBeginning) page.older()
            header: Text {
                width: thread.width
                height: visible ? implicitHeight + 24 : 0
                visible: page.messages.length > 0 && text !== ""
                text: page.fetching ? qsTr("Loading older messages…") : page.more ? "" : page.keeps
                horizontalAlignment: Text.AlignHCenter
                color: page.messageDim
                font.family: Theme.font
                font.pixelSize: Theme.textSmall
            }
            verticalLayoutDirection: ListView.TopToBottom
            delegate: Item {
                required property var modelData
                width: thread.width
                height: bubble.height
                Rectangle {
                    id: bubble
                    anchors.right: modelData.mine ? parent.right : undefined
                    width: Math.min(body.implicitWidth + 48, thread.width * (page.flat ? 0.5 : 0.75))
                    height: body.implicitHeight + (Theme.panes ? 32 : 28)
                    radius: Theme.radius
                    color: Theme.panes ? (modelData.mine ? Theme.neutralButton : Theme.surface)
                                        : modelData.mine ? Theme.fade(Theme.accent, 0.55) : Theme.glassLight
                    Text {
                        id: body
                        anchors.centerIn: parent
                        width: Math.min(implicitWidth, thread.width * (page.flat ? 0.5 : 0.75) - 48)
                        text: modelData.text
                        color: page.messageText
                        wrapMode: Text.Wrap
                        textFormat: Text.PlainText
                        font.family: Theme.font
                        font.pixelSize: Theme.panes ? Theme.textSmall : Theme.textBody
                    }
                }
            }
        }
        EdgeFade {
            id: threadFade
            target: thread
            topFadeHeight: thread.contentY - thread.originY > 2 ? 36 : 0
            fadeHeight: thread.contentHeight + thread.originY - thread.contentY > thread.height + 2 ? 48 : 0
        }
        Text {   // empty, loading, chat not offered on this network, or an error
            anchors.centerIn: parent
            width: parent.width - 80
            horizontalAlignment: Text.AlignHCenter
            visible: page.messages.length === 0
            text: !page.loaded ? qsTr("Loading…")
                : page.error ? page.error
                : !page.canChat ? qsTr("%1 chat isn't available on the console.").arg(Format.providerName(page.friend.network))
                : page.keeps ? qsTr("No recent messages. %1").arg(page.keeps)
                : qsTr("No messages yet. Say hello.")
            color: page.messageDim
            wrapMode: Text.WordWrap
            font.family: Theme.font
            font.pixelSize: Theme.textBody
        }
        Text {
            anchors { left: parent.left; leftMargin: 32; bottom: draftBox.visible ? draftBox.top : parent.bottom; bottomMargin: 12 }
            visible: page.typing
            text: qsTr("%1 is typing…").arg(page.friend.name)
            color: page.messageDim
            font.family: Theme.font
            font.pixelSize: Theme.textSmall
        }
        Rectangle {   // what is being typed
            id: draftBox
            visible: keyboard.visible
            anchors { left: parent.left; right: parent.right; bottom: parent.bottom; margins: 20 }
            height: 72
            radius: Theme.pill(72)
            color: Theme.glassLight
            border.width: 2
            border.color: Theme.accent
            Text {
                anchors { fill: parent; leftMargin: 28; rightMargin: 28 }
                verticalAlignment: Text.AlignVCenter
                text: page.draft || qsTr("Message %1").arg(page.friend.name)
                color: page.draft ? page.messageText : page.messageDim
                elide: Text.ElideLeft
                font.family: Theme.font
                font.pixelSize: Theme.textBody
            }
        }
    }

    OnScreenKeyboard {
        id: keyboard
        visible: false
        z: 5
        anchors { horizontalCenter: parent.horizontalCenter; bottom: parent.bottom }
        function close() { visible = false; (page.flat ? answers : actions).forceActiveFocus() }
        onTyped: (text) => page.draft = page.draft + text
        onBackspace: page.draft = page.draft.slice(0, -1)
        onEnter: { page.send(page.draft); page.draft = ""; close() }
        onClosed: close()
    }
}
