import QtQuick
import Mudos

// Steam Input layouts for the running game: the player's own (from their
// Steam account) and the Steam Community's, best rated first. Choosing one
// makes it the game's Custom controls (daemon: gamepad.layouts, applyLayout).
SubPage {
    id: page
    property string gameId: ""
    property string gameTitle: ""
    property var onSaved: null
    property var onClose: () => shell.pop()

    title: qsTr("Steam layouts · %1").arg(gameTitle || qsTr("Game"))
    hints: [{ button: "a", text: qsTr("Use") }, { button: "b", text: qsTr("Back") }]
    onBack: function() { onClose(); return true }

    property var own: []
    property var community: []
    property string communityError: ""
    property bool applying: false
    loading: !loaded
    onRetry: () => load()

    function load() {
        loadError = ""
        Backend.call("gamepad.layouts", { gameId: gameId }, (r, err) => {
            page.answered(err)
            if (err) return
            page.own = r.own || []
            page.community = r.community || []
            page.communityError = r.communityError || ""
            Qt.callLater(() => menu.forceActiveFocus())
        })
    }
    Component.onCompleted: load()

    function apply(item) {
        if (applying) return
        applying = true
        Backend.call("gamepad.applyLayout", { gameId: gameId, id: item.id }, (r, err) => {
            page.applying = false
            if (err) { shell.toast(err, "bad"); return }
            const left = (r.unsupported || []).join(", ")
            shell.toast(left ? qsTr("Using %1 (not played here: %2)").arg(r.applied).arg(left)
                             : qsTr("Using %1").arg(r.applied), "good")
            if (page.onSaved) page.onSaved(r)
            page.onClose()
        })
    }

    aside: ({
        title: qsTr("Steam layouts"),
        about: qsTr("Layouts made for this game in Steam: yours, then the Steam Community's most liked. Gyro, trackpads, back buttons, long presses and layers all come across."),
        note: page.communityError,
    })

    MenuList {
        id: menu
        anchors { left: parent.left; top: parent.top; bottom: parent.bottom }
        width: page.listWidth
        clip: true
        focus: true
        items: {
            const rows = []
            for (const o of page.own)
                rows.push({ text: o.name, subtitle: qsTr("Yours"), detail: o.mode === "kbm" ? qsTr("Keyboard and mouse") : "",
                            action: () => page.apply(o) })
            for (const c of page.community) {
                const likes = c.likes ? qsTr("%1 likes").arg(Format.number(c.likes)) : ""
                rows.push({ text: c.name, subtitle: [c.author, likes].filter(s => !!s).join(" · "),
                            action: () => page.apply(c) })
            }
            if (!rows.length)
                rows.push({ text: page.loading ? qsTr("Looking…") : qsTr("No layouts for this game yet"), enabled: false })
            return rows
        }
    }
}
