import QtQuick
import Mudos

// Choose a game's cover, background, logo or icon from SteamGridDB / IGDB.
// LT/RT: kind; A: use it; Y: back to the default.
SubPage {
    id: page
    property string gameId: ""
    readonly property var game: { Backend.games.revision; return Backend.games.get(gameId) }
    property int kindIndex: 0
    readonly property var kinds: [{ id: "cover", name: qsTr("Cover") }, { id: "hero", name: qsTr("Background") },
                                  { id: "logo", name: qsTr("Logo") }, { id: "icon", name: qsTr("Icon") }]
    readonly property string kind: kinds[kindIndex].id
    property var options: []
    property bool fetching: false   // its own wait (not SubPage.loading: the tabs stay)
    property string error: ""
    readonly property bool hasSubFrame: Theme.layout === "liquid"
    zone: "installed"
    title: Theme.panes ? qsTr("Artwork") : !hasSubFrame && game && game.title ? qsTr("Artwork, %1").arg(game.title) : qsTr("Artwork")
    subtitle: hasSubFrame && game && game.title ? game.title : ""
    hints: Theme.panes ? [{ button: "a", text: qsTr("Open") }, { button: "b", text: qsTr("Back") }] : [{ button: "a", text: qsTr("Use") }, { button: "y", text: qsTr("Original picture") }, { button: "b", text: qsTr("Back") }]

    function load() {
        fetching = true
        error = ""
        options = []
        const wanted = kind
        Backend.call("metadata.artOptions", { gameId: gameId, kind: wanted }, (r, err) => {
            if (!page || wanted !== page.kind) return
            page.fetching = false
            if (err) page.error = err
            else page.options = r || []
            grid.currentIndex = 0
        })
    }
    onKindChanged: load()
    Component.onCompleted: load()

    Keys.onPressed: (event) => {
        if (!Theme.panes && event.key === Buttons.lt) { kindIndex = (kindIndex + kinds.length - 1) % kinds.length; Sounds.play("chip"); event.accepted = true }
        else if (!Theme.panes && event.key === Buttons.rt) { kindIndex = (kindIndex + 1) % kinds.length; Sounds.play("chip"); event.accepted = true }
        else if (event.key === Buttons.y && (!Theme.panes || flat.openRow >= 0)) {
            if (Busy.run("art:" + gameId, "", "library.setArt", { gameId: gameId, kind: kind, url: "" },
                         () => page.shell.toast(qsTr("The original picture is back"), "good"), { limit: 60000 }))
                page.shell.toast(qsTr("Changing the artwork…"), "info")
            event.accepted = true
        }
    }

    function use(o) {
        if (!o) return
        if (Busy.run("art:" + gameId, "", "library.setArt", { gameId: gameId, kind: kind, url: o.url },
                     () => page.shell.toast(qsTr("Artwork changed"), "good"), { limit: 60000 }))
            page.shell.toast(qsTr("Changing the artwork…"), "info")
    }
    // Hard-edged: a row for each, its pictures in a strip under the open one.
    MenuList {
        id: flat
        visible: Theme.panes
        focus: Theme.panes
        clip: false          // the strip runs off the screen's edge
        width: page.listWidth
        height: parent.height
        onOpenRowChanged: if (openRow >= 0) page.kindIndex = openRow
        items: !Theme.panes ? [] : page.kinds.map((k, i) => ({ key: k.id, text: k.name, body: strip,
            value: openKey !== k.id || page.kindIndex !== i ? "" : page.fetching ? qsTr("Looking…") : page.options.length ? qsTr("%1 to choose from").arg(Format.number(page.options.length)) : "" }))
    }
    Component {
        id: strip
        FocusScope {
            id: holder
            readonly property var hints: [{ button: "a", text: qsTr("Use") }, { button: "y", text: qsTr("Original picture") }, { button: "b", text: qsTr("Back") }]
            readonly property size card: page.kind === "cover" ? Qt.size(232, 348) : page.kind === "hero" ? Qt.size(504, 284) : page.kind === "icon" ? Qt.size(200, 200) : Qt.size(368, 160)
            height: 20 + card.height + 24
            Notice {
                x: 24; y: 20
                visible: !page.fetching && page.options.length === 0
                maxWidth: 1100
                text: page.error || qsTr("No pictures found for this game.")
                color: page.error ? Theme.warn : Theme.textDim
            }
            ListView {
                id: pictures
                focus: true
                x: 24; y: 20
                width: page.width + 72 - x     // to the edge of the screen
                height: holder.card.height
                orientation: ListView.Horizontal
                spacing: 40
                rightMargin: 96
                cacheBuffer: 1200
                keyNavigationEnabled: false
                highlightFollowsCurrentItem: false
                model: page.options
                onCurrentIndexChanged: reveal()
                function reveal() {
                    const step = holder.card.width + spacing, x = currentIndex * step
                    const room = width - rightMargin
                    if (x < contentX) slide.to = x
                    else if (x + holder.card.width > contentX + room) slide.to = x + holder.card.width - room
                    else return
                    slide.restart()
                }
                NumberAnimation { id: slide; target: pictures; property: "contentX"; duration: Theme.fast; easing.type: Easing.OutCubic }
                delegate: BlockPicture {
                    required property var modelData
                    required property int index
                    width: holder.card.width
                    height: holder.card.height
                    source: modelData.thumb
                    whole: page.kind === "logo"
                    label: (page.game.art || {})[page.kind] === modelData.url ? qsTr("In use") : ""
                    selected: index === pictures.currentIndex && pictures.activeFocus
                    onActivated: { pictures.currentIndex = index; pictures.forceActiveFocus(); page.use(modelData) }
                }
                Keys.onPressed: (event) => {
                    const by = event.key === Qt.Key_Left ? -1 : event.key === Qt.Key_Right ? 1 : 0
                    if (by && currentIndex + by >= 0 && currentIndex + by < count) { currentIndex += by; Sounds.play("move"); event.accepted = true }
                    else if (by > 0) event.accepted = true
                    else if (Buttons.is(event, Buttons.a)) { page.use(page.options[currentIndex]); event.accepted = true }
                }
            }
        }
    }

    ChipBar {
        id: chips
        visible: !Theme.panes
        height: visible ? implicitHeight : 0
        width: parent.width
        chips: page.kinds.map(k => ({ name: k.name + ((page.game.customArt || []).indexOf(k.id) >= 0 ? qsTr(", yours") : "") }))
        current: page.kindIndex
        onPicked: (i) => page.kindIndex = i
    }

    Loading { id: fetchWait; active: page.fetching && !Theme.panes }
    Grid {   // the artwork to come: empty tiles in the grid's own shape (no pop-in)
        visible: fetchWait.shown
        x: grid.x
        y: grid.y
        columns: Math.max(1, Math.floor(grid.width / grid.cellWidth))
        Repeater {
            model: parent.columns * Math.max(1, Math.floor(grid.height / grid.cellHeight))
            Item {
                width: grid.cellWidth
                height: grid.cellHeight
                Placeholder { anchors { fill: parent; margins: 14 } shape: "card" }
            }
        }
    }
    Notice {
        anchors.centerIn: parent
        visible: !Theme.panes && !page.fetching && (!!page.error || page.options.length === 0)
        maxWidth: 1100
        text: page.error ? page.error : qsTr("No pictures found for this game.")
        color: page.error ? Theme.warn : Theme.textDim
    }

    GridView {
        id: grid
        visible: !Theme.panes
        focus: !Theme.panes
        anchors { left: parent.left; right: parent.right; top: chips.bottom; bottom: parent.bottom; topMargin: 32 }
        readonly property bool tall: page.kind === "cover"
        cellWidth: tall ? 236 : 440
        cellHeight: tall ? 340 : (page.kind === "logo" ? 200 : 270)
        model: Theme.panes ? [] : page.options
        clip: true
        keyNavigationEnabled: true
        highlightRangeMode: GridView.ApplyRange
        preferredHighlightBegin: 20
        preferredHighlightEnd: height - 60
        highlightMoveDuration: Theme.fast
        cacheBuffer: 600
        delegate: Item {
            required property var modelData
            required property int index
            // Never clipped (docs/themes/README.md): shown while all of it is in view.
            opacity: Ui.fits(y, height, grid.contentY, grid.height) ? 1 : 0
            Behavior on opacity { NumberAnimation { duration: Theme.fast } }
            width: grid.cellWidth
            height: grid.cellHeight
            z: current ? 1 : 0
            readonly property bool current: GridView.isCurrentItem && grid.activeFocus
            readonly property bool inUse: (page.game.art || {})[page.kind] === modelData.url
            Rectangle {
                anchors { fill: parent; margins: 10 }
                radius: Theme.radius
                color: page.kind === "logo" ? Theme.surfaceHigh : Theme.surface
                border.width: parent.inUse ? 2 : 0
                border.color: Theme.good
                CardChosen { anchors.fill: parent; z: 1; selected: parent.parent.current }
                Rounded {
                    anchors { fill: parent; margins: page.kind === "logo" ? 18 : 4 }
                    radius: Math.max(0, Theme.radius - 4)
                    Text {
                        anchors { fill: parent; margins: 18 }
                        horizontalAlignment: Text.AlignHCenter
                        verticalAlignment: Text.AlignVCenter
                        wrapMode: Text.WordWrap
                        visible: artworkImage.status !== Image.Ready
                        text: qsTr("%1 %2").arg(page.kinds[page.kindIndex].name).arg(Format.number(index + 1))
                              + "\n" + (artworkImage.status === Image.Error ? qsTr("Preview unavailable") : qsTr("Loading preview…"))
                        color: Theme.text
                        font.family: Theme.font
                        font.pixelSize: Theme.textSmall
                    }
                    Image {
                        id: artworkImage
                        anchors.fill: parent
                        source: modelData.thumb
                        fillMode: page.kind === "logo" ? Image.PreserveAspectFit : Image.PreserveAspectCrop
                        asynchronous: true
                        sourceSize: Qt.size(width, height)
                    }
                }
                Rectangle {   // a dark pill, readable on any picture
                    visible: parent.parent.inUse
                    anchors { right: parent.right; bottom: parent.bottom; margins: 12 }
                    width: useText.implicitWidth + 28; height: 40; radius: Theme.corner(20)
                    color: Theme.fade(Theme.background, 0.86)
                    Text {
                        id: useText
                        anchors.centerIn: parent
                        text: qsTr("In use")
                        color: Theme.text
                        font.family: Theme.font
                        font.pixelSize: Theme.textSmall
                        font.weight: Font.DemiBold
                    }
                }
            }
        }
        Keys.onPressed: (event) => {
            Sounds.step(grid, event)
            if (!Buttons.is(event, Buttons.a)) return
            page.use(page.options[currentIndex])
            event.accepted = true
        }
    }
}
