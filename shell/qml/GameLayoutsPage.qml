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

    readonly property var applyingId: Busy.about("layout:" + gameId)
    function apply(item) {
        Busy.run("layout:" + gameId, qsTr("Using %1…").arg(item.name), "gamepad.applyLayout", { gameId: gameId, id: item.id }, r => {
            const left = (r.unsupported || []).join(", ")
            shell.toast(left ? qsTr("Using %1 (not played here: %2)").arg(r.applied).arg(left)
                             : qsTr("Using %1").arg(r.applied), "good")
            if (page.onSaved) page.onSaved(r)
            page.onClose()
        }, { about: item.id })
    }

    // The highlighted layout, drawn as the Controls overlay would draw it
    // once applied (gamepad.previewLayout reads it without applying it).
    property var previews: ({})
    property string previewId: ""
    readonly property var preview: previews[previewId] || null
    readonly property var highlighted: menu.selected && menu.selected.layout ? menu.selected.layout : null
    onHighlightedChanged: previewTimer.restart()
    Timer {
        id: previewTimer
        interval: 350   // scrolling past a row does not download it
        onTriggered: {
            const item = page.highlighted
            page.previewId = item ? item.id : ""
            if (!item || page.previews[item.id]) return
            const id = item.id
            Backend.call("gamepad.previewLayout", { gameId: page.gameId, id: id }, (r, err) => {
                const next = Object.assign({}, page.previews)
                next[id] = err ? { error: String(err) } : r
                page.previews = next
            })
        }
    }

    MenuList {
        id: menu
        anchors { left: parent.left; top: parent.top; bottom: parent.bottom }
        width: Theme.hubListWidth   // the preview takes the rest
        focus: true
        items: {
            const rows = []
            for (const o of page.own)
                rows.push({ text: o.name, subtitle: qsTr("Yours"), detail: o.mode === "kbm" ? qsTr("Keyboard and mouse") : "",
                            layout: o, busy: page.applyingId === o.id ? Busy.text("layout:" + page.gameId) : "", action: () => page.apply(o) })
            for (const c of page.community) {
                const likes = c.likes ? qsTr("%1 likes").arg(Format.number(c.likes)) : ""
                rows.push({ text: c.name, subtitle: [c.author, likes].filter(s => !!s).join(" · "),
                            layout: c, busy: page.applyingId === c.id ? Busy.text("layout:" + page.gameId) : "", action: () => page.apply(c) })
            }
            if (!rows.length)
                rows.push({ text: page.loading ? qsTr("Looking…") : qsTr("No layouts for this game yet"), enabled: false })
            return rows
        }
    }

    Item {
        id: previewArea
        anchors { left: menu.right; leftMargin: 40; right: parent.right; top: parent.top; bottom: parent.bottom }
        Column {
            id: about
            width: parent.width
            spacing: 6
            Text {
                width: parent.width
                wrapMode: Text.WordWrap
                maximumLineCount: 2
                elide: Text.ElideRight
                visible: text !== ""
                text: page.highlighted ? page.highlighted.description || "" : page.communityError
                color: Theme.textDim
                font.family: Theme.font
                font.pixelSize: Theme.textSmall
            }
            Text {
                width: parent.width
                wrapMode: Text.WordWrap
                visible: text !== ""
                text: !page.preview ? ""
                      : page.preview.error ? page.preview.error
                      : (page.preview.unsupported || []).length
                        ? qsTr("Not played here: %1").arg(page.preview.unsupported.join(", ")) : ""
                color: page.preview && page.preview.error ? Theme.bad : Theme.text
                font.family: Theme.font
                font.pixelSize: Theme.textSmall
                font.weight: Font.DemiBold
            }
        }
        ControllerMap {
            anchors { left: parent.left; right: parent.right; top: about.bottom; topMargin: 16; bottom: parent.bottom }
            visible: !!page.preview && !!page.preview.profile
            profile: page.preview ? page.preview.profile || null : null
        }
        Text {
            anchors.centerIn: parent
            visible: !!page.highlighted && !page.preview
            text: qsTr("Reading the layout…")
            color: Theme.textDim
            font.family: Theme.font
            font.pixelSize: Theme.textBody
        }
    }
}
