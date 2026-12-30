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
    property bool onBlade: false
    readonly property color messageText: onBlade ? "#1a2024" : Theme.text
    readonly property color messageDim: onBlade ? "#444b51" : Theme.textDim
    signal backRequested()
    bare: embedded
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
    title: friend.name || "Friend"
    hints: keyboard.visible ? [{ button: "a", text: "Type" }, { button: "y", text: "Space" }, { button: "start", text: "Send" }, { button: "b", text: "Close" }]
                            : actions.items.length ? [{ button: "a", text: "Select" }, { button: "b", text: "Back" }]
                            : [{ button: "b", text: "Back" }]
    function status(f) {
        if (f.state === "ingame") return "Playing " + (f.game || "a game")
        if (f.state === "online") return f.network === "epic" ? "Online recently" : "Online"
        if (f.state === "away") return "Away"
        return f.lastSeen ? "Last seen " + Format.ago(f.lastSeen) : "Offline"
    }

    readonly property var quick: ["Want to play?", "On my way", "Give me 5 minutes", "GG!", "Can't right now"]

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
    function add(msg) {
        if (!msg || !msg.text) return
        const t = msg.time || 0
        // Deduplicate live echoes arriving right after an immediate optimistic send.
        for (let i = messages.length - 1; i >= Math.max(0, messages.length - 6); i--) {
            const m = messages[i]
            if (!!m.mine === !!msg.mine && m.text === msg.text && Math.abs((m.time || 0) - t) < 15)
                return
        }
        messages = messages.concat([msg])
        Qt.callLater(() => thread.positionViewAtEnd())
    }
    function reconcileHistory(remote) {
        if (!remote || !remote.length) return
        const prevLen = messages.length
        const prevLast = prevLen ? messages[prevLen - 1] : null
        const nextLast = remote[remote.length - 1]
        if (remote.length !== prevLen
            || !prevLast
            || prevLast.text !== nextLast.text
            || !!prevLast.mine !== !!nextLast.mine
            || Math.abs((prevLast.time || 0) - (nextLast.time || 0)) > 2) {
            messages = remote
            Qt.callLater(() => thread.positionViewAtEnd())
        }
    }

    Component.onCompleted: Backend.call("social.open", { key: friend.key }, (r, err) => {
        page.loaded = true
        if (err) { page.error = err; return }
        if (r.friend && r.friend.key) page.friend = r.friend
        page.messages = r.messages || []
        page.error = r.error || ""
        Qt.callLater(() => thread.positionViewAtEnd())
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
                if (!err && r && r.messages) page.reconcileHistory(r.messages)
            })
        }
    }

    Backing { target: who; padding: 20 }
    Row {   // who
        id: who
        width: page.listWidth * 0.8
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
            Text {
                width: parent.width
                text: Format.spaced([page.status(page.friend), Format.providerName(page.friend.network)])
                color: page.onBlade ? page.messageDim : page.friend.state === "ingame" ? Theme.good : Theme.textDim
                fontSizeMode: Text.HorizontalFit
                minimumPixelSize: Math.round(Theme.textSmall * 0.8)
                elide: Text.ElideRight
                font.family: Theme.font
                font.pixelSize: Theme.textSmall
            }
        }
    }

    MenuList {
        id: actions
        focus: !keyboard.visible
        y: who.height + 36
        width: page.listWidth * 0.8
        height: parent.height - y
        rowHeight: 84
        items: [
            page.canChat ? { text: "Reply", detail: page.sending.some(t => !page.quick.includes(t)) ? qsTr("Sending…") : "", action: () => { keyboard.visible = true; keyboard.forceActiveFocus() } } : null,
            page.running && page.friend.canInvite
                ? { text: "Invite to " + page.running.title, busy: Busy.text("invite:" + page.friend.key), action: () =>
                    Busy.run("invite:" + page.friend.key, qsTr("Inviting %1…").arg(page.friend.name), "social.invite", { key: page.friend.key },
                             () => page.shell.toast(qsTr("Invited %1").arg(page.friend.name), "good")) } : null,
            page.friend.state === "ingame" && page.friend.game
                ? { text: "Join: " + page.friend.game,
                    detail: page.friend.installed ? "" : page.friend.gameId ? "Not installed" : "Not owned",
                    enabled: !!page.friend.installed && !page.running,
                    busy: Busy.text("join"),
                    action: () => Busy.run("join", qsTr("Starting %1…").arg(page.friend.game), "social.join", { key: page.friend.key }, () =>
                        page.shell.toast("Starting " + page.friend.game + ". Join " + page.friend.name
                                         + " from the game's friends or invite screen.", "good"),
                        { limit: 180000, recheck: finish => page.shell.recheckRunning(finish) }) } : null
        ].concat(page.canChat ? page.quick.map(q => ({ text: "“" + q + "”", detail: "Send",
                                                          busy: page.sending.includes(q) ? qsTr("Sending…") : "", action: () => page.send(q) })) : [])
         .filter(x => x)
    }

    // ---- the conversation ----
    Item {
        id: pane
        x: actions.width + 48
        width: parent.width - x
        height: keyboard.visible ? parent.height - keyboard.height - 24 : parent.height
        Glass { anchors.fill: parent; radius: Theme.radiusLarge }

        ListView {
            id: thread
            anchors { fill: parent; margins: 28; bottomMargin: draftBox.visible ? draftBox.height + 40 : 28 }
            spacing: 14
            clip: true
            layer.enabled: (thread.contentY - thread.originY > 2) || (thread.contentHeight + thread.originY - thread.contentY > thread.height + 2)
            layer.effect: MultiEffect {
                maskEnabled: true
                maskSource: threadFade
                maskThresholdMin: 0.5
                maskSpreadAtMin: 1.0
            }
            model: page.messages
            verticalLayoutDirection: ListView.TopToBottom
            delegate: Item {
                required property var modelData
                width: thread.width
                height: bubble.height
                Rectangle {
                    id: bubble
                    anchors.right: modelData.mine ? parent.right : undefined
                    width: Math.min(body.implicitWidth + 48, thread.width * 0.75)
                    height: body.implicitHeight + 28
                    radius: Theme.radius
                    color: page.onBlade ? (modelData.mine ? "#d8e8cc" : "#dde4e9")
                                        : modelData.mine ? Theme.fade(Theme.accent, 0.55) : Theme.glassLight
                    Text {
                        id: body
                        anchors.centerIn: parent
                        width: Math.min(implicitWidth, thread.width * 0.75 - 48)
                        text: modelData.text
                        color: page.messageText
                        wrapMode: Text.Wrap
                        textFormat: Text.PlainText
                        font.family: Theme.font
                        font.pixelSize: Theme.textBody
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
            text: !page.loaded ? "Loading…"
                : page.error ? page.error
                : !page.canChat ? Format.providerName(page.friend.network) + " chat isn't available on the console. "
                                  + page.friend.name + " is " + (page.friend.state === "offline" ? "offline." : "online.")
                : "No messages yet. Say hello."
            color: page.messageDim
            wrapMode: Text.WordWrap
            font.family: Theme.font
            font.pixelSize: Theme.textBody
        }
        Text {
            anchors { left: parent.left; leftMargin: 32; bottom: draftBox.visible ? draftBox.top : parent.bottom; bottomMargin: 12 }
            visible: page.typing
            text: page.friend.name + " is typing…"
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
            color: page.onBlade ? "#edf1f3" : Theme.glassLight
            border.width: 2
            border.color: Theme.accent
            Text {
                anchors { fill: parent; leftMargin: 28; rightMargin: 28 }
                verticalAlignment: Text.AlignVCenter
                text: page.draft || "Message " + page.friend.name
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
        function close() { visible = false; actions.forceActiveFocus() }
        onTyped: (text) => page.draft = page.draft + text
        onBackspace: page.draft = page.draft.slice(0, -1)
        onEnter: { page.send(page.draft); page.draft = ""; close() }
        onClosed: close()
    }
}
