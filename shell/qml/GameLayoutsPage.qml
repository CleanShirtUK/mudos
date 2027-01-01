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
    property bool rowsOnly: false         // another list draws its choices (ControlRows)
    zone: "installed"
    pane: null
    property var onClose: () => shell.pop()

    title: qsTr("Steam Input layouts")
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
            if (!page.rowsOnly) Qt.callLater(() => menu.forceActiveFocus())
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
    property var highlighted: menu.selected && menu.selected.layout ? menu.selected.layout : null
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

    // For a list of its own (hard-edged): each layout, and a picture of the one
    // the player is on, beside them.
    readonly property var choices: !loaded ? [{ text: loadError || qsTr("Looking…"), enabled: false }]
        : own.concat(community).map(l => ({ text: l.name, value: l.name, key: l.id, layout: l, action: () => page.apply(l) })).concat(
          own.length + community.length ? [] : [{ text: communityError || qsTr("Nobody has shared any for this game yet"), enabled: false }])
    readonly property Component picture: Component {
        Item {
            height: map.height + 24 + told.height
            ControllerMap {
                id: map
                width: parent.width
                height: 521
                visible: !!page.preview && !!page.preview.profile
                profile: page.preview ? page.preview.profile || null : null
            }
            Text {
                visible: !!page.highlighted && !page.preview
                anchors.centerIn: map
                text: qsTr("Loading…")
                color: Theme.textDim
                font.family: Theme.font
                font.pixelSize: Theme.textBody
            }
            Text {
                id: told
                y: map.height + 24
                width: parent.width
                readonly property var on: page.highlighted
                text: !on ? "" : [page.preview && page.preview.error || "",
                                  page.preview && (page.preview.unsupported || []).length ? qsTr("Not played here: %1").arg(page.preview.unsupported.join(", ")) : "",
                                  on.author && on.likes ? qsTr("By %1, %2 likes").arg(on.author).arg(Format.number(on.likes))
                                  : on.author ? qsTr("By %1").arg(on.author) : on.likes ? qsTr("%1 likes").arg(Format.number(on.likes)) : page.own.includes(on) ? qsTr("Yours") : ""].filter(x => x).join("\n")
                textFormat: Text.PlainText
                color: Theme.text
                font.family: Theme.font
                font.pixelSize: Theme.textSmall
                wrapMode: Text.WordWrap
            }
        }
    }

    MenuList {
        id: menu
        visible: !page.rowsOnly
        anchors { left: parent.left; top: parent.top; bottom: parent.bottom }
        width: Theme.hubListWidth   // the preview takes the rest
        focus: true
        items: {
            const rows = []
            if (page.rowsOnly) return rows
            for (const o of page.own)
                rows.push({ text: o.name, detail: qsTr("Yours"),
                            layout: o, busy: page.applyingId === o.id ? Busy.text("layout:" + page.gameId) : "", action: () => page.apply(o) })
            for (const c of page.community) {
                const likes = c.likes ? qsTr("%1 likes").arg(Format.number(c.likes)) : ""
                rows.push({ text: c.name, detail: likes,
                            layout: c, busy: page.applyingId === c.id ? Busy.text("layout:" + page.gameId) : "", action: () => page.apply(c) })
            }
            if (!rows.length)
                rows.push({ text: page.loading ? qsTr("Looking…") : qsTr("Nobody has shared any for this game yet"), enabled: false })
            return rows
        }
    }

    Glass {
        id: previewArea
        light: true
        quiet: true
        x: Theme.panes ? menu.width + 48 : page.asideX
        width: parent.width - x
        height: parent.height
        visible: !page.rowsOnly
        Column {
            id: about
            anchors { left: parent.left; right: parent.right; top: parent.top; margins: previewArea.open ? 0 : Theme.inset; leftMargin: previewArea.open ? 24 : Theme.inset; rightMargin: previewArea.open ? 24 : Theme.inset }
            spacing: 16
            Text {
                width: parent.width
                visible: text !== ""
                text: page.highlighted ? page.highlighted.name : ""
                textFormat: Text.PlainText
                color: Theme.text
                font.family: Theme.headingFont
                font.pixelSize: Theme.textLarge
                font.weight: Theme.headingWeight
                wrapMode: Text.WordWrap
                maximumLineCount: 2
                elide: Text.ElideRight
            }
            Text {
                width: parent.width
                wrapMode: Text.WordWrap
                maximumLineCount: 2
                elide: Text.ElideRight
                visible: text !== ""
                text: !page.highlighted ? page.communityError : page.highlighted.author ? qsTr("By %1").arg(page.highlighted.author)
                      : qsTr("Use a layout made by you or other Steam players.")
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
            anchors { left: parent.left; right: parent.right; top: about.bottom; bottom: parent.bottom; margins: previewArea.open ? 0 : Theme.inset; topMargin: Theme.inset }
            visible: !!page.preview && !!page.preview.profile
            profile: page.preview ? page.preview.profile || null : null
        }
        Text {
            anchors.centerIn: parent
            visible: !!page.highlighted && !page.preview
            text: qsTr("Loading…")
            color: Theme.textDim
            font.family: Theme.font
            font.pixelSize: Theme.textBody
        }
    }
}
