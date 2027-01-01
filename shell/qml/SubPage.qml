import QtQuick
import Mudos

// Every settings page: a title, B to go back, button hints, and optionally
// `aside`: a DetailPanel on the right about what is selected (lists then use
// `listWidth`, narrower to make room for it). The chrome around the content is
// the theme's layout (Theme.part("Frame")); it says where the content goes.
//
// `loading` (P8): until a page's first answer from the daemon arrives it shows
// waiting dots instead of the defaults it starts with, which read as real
// values ("Not set up"). If that first answer fails, `loadError` says why and
// A calls `onRetry`. The content takes key focus back as it appears, with its
// list where it was.
FocusScope {
    id: page
    property var shell
    property string title: ""
    property string subtitle: ""
    property string paneTitle: ""      // in a pane, for what is not its category's name
    property var hints: [{ button: "b", text: qsTr("Back") }]
    default property alias content: body.data
    property var aside: null
    // (Hard-edged, a row opens in the list itself: MenuList.tree.)
    readonly property bool hasAside: !Theme.panes && !!aside
    property var onBack: null
    // Hard-edged: the area of the main bar it belongs to (Panes.areas), and what
    // is on the pane down its left: { title, rows, at } (Panes), by itself the
    // categories of Settings with `category` open. A page of its own shape, with
    // no such pane, says null. `detail`: a word or two at the end of its title.
    property string zone: "settings"
    property string category: ""
    property var pane: zone === "settings" && !busyScreen ? ({ title: qsTr("Settings"), rows: Panes.settings, at: category }) : null
    property string detail: ""
    // The console is busy or not set up yet: no way off it.
    property bool busyScreen: !!shell && shell.settingUp === true
    function enterBar() { return !bare && !!frame.item && !!frame.item.bar && frame.item.bar.enter() }
    function leaveBar() { body.forceActiveFocus() }
    // The list's A or Right: into the chosen row's options, on the right.
    function enterOptions(list) { return !!aside && sidePanel.visible && sidePanel.enter(list) }
    readonly property bool choosing: sidePanel.choosing
    readonly property var rowMenu: body.menu
    readonly property bool flowing: body.flowing      // its list goes the height of the screen
    property bool bare: false
    readonly property bool wholeScreen: !bare
    readonly property int listWidth: Theme.panes || Theme.crossed ? area.width : hasAside ? Theme.hubListWidth : (bare ? Math.round(width * 0.48) : Theme.listWidth)
    readonly property real asideX: listWidth + 48
    // The panel's least height: pages match it to their list so the two line up.
    property real asideMinHeight: 0
    property bool loading: false
    // While it waits, empty rows where its list will be (and an empty panel
    // where its side panel will be): no pop-in (docs/themes/README.md).
    property int waitRows: 5
    property bool waitCards: false   // a page of cards: empty cards, not rows
    property real waitTop: 0     // where its list starts, below anything above it
    Loading { id: wait; active: page.loading && !page.loadError }
    property string loadError: ""
    property var onRetry: null
    // Pages that wait set `loading: !loaded` and pass each first-load answer's
    // error here: true if it can be used.
    property bool loaded: false
    function answered(err) {
        if (err) {
            if (!loaded) loadError = String(err)
            return false
        }
        loaded = true
        loadError = ""
        return true
    }
    // What the frame shows: while waiting only Back (and Retry after a failure).
    readonly property var shownHints: Theme.panes && !loading ? body.menu && body.menu.setting ? [{ button: body.menu.lit.edits, text: qsTr("Confirm") }] : body.menu && body.menu.bodyHints.length ? body.menu.bodyHints : (body.menu && body.menu.activeFocus ? hints.filter(h => h.button !== "a" || body.menu.verb)
            .map(h => h.button === "a" && generic.includes(h.text) ? { button: "a", text: body.menu.verb }
                    : h.button === "b" && body.menu.openKey ? { button: "b", text: qsTr("Back") } : h) : hints)
        : choosing ? [{ button: "a", text: qsTr("Select") }, { button: "b", text: qsTr("Back") }]
        : !loading ? hints.map(h => h.button === "a" && aside && aside.options && aside.options.length && "current" in aside ? { button: "a", text: qsTr("Change") } : h)
        : (loadError && onRetry ? [{ button: "a", text: qsTr("Try again") }] : [])
          .concat(offline ? [{ button: "x", text: qsTr("Wi-Fi settings") }] : [], [{ button: "b", text: qsTr("Back") }])
    readonly property var generic: [qsTr("Select"), qsTr("Change"), qsTr("Open"), qsTr("Use")]
    // The usual reason a page can't load, and one the player can mend here.
    readonly property bool offline: !!loadError && !Boot.online
    readonly property rect area: bare ? Qt.rect(0, 0, width, height) : (frame.item ? frame.item.area : Qt.rect(Theme.margin, 192, width - 2 * Theme.margin, 700))

    Keys.onPressed: (event) => {
        if (event.accepted) return
        if (Buttons.is(event, Buttons.b)) {
            if (page.onBack && page.onBack()) { event.accepted = true; return }
            if (bare) return      // in a pane: what B leaves is the pane's to say
            shell.pop(); event.accepted = true
        } else if (Theme.crossed && !bare && event.key === Qt.Key_Left && Ui.laid(page.width)) {   // out, as in from the cross
            if (!event.isAutoRepeat && !(page.onBack && page.onBack())) shell.pop()
            event.accepted = true
        } else if (event.key === Qt.Key_Up && !event.isAutoRepeat && page.enterBar()) event.accepted = true
    }
    // A theme drawn in big pixels (Theme.pixelate > 1): the page is rendered
    // that much smaller and blown up with hard edges.
    layer.enabled: !bare && Theme.pixelate > 1
    layer.smooth: false
    layer.textureSize: Qt.size(width / Theme.pixelate, height / Theme.pixelate)

    Loader {
        id: frame
        anchors.fill: parent
        active: !page.bare
        source: Theme.part("Frame")
        onLoaded: item.page = page
    }
    // A frame drawn as a window (Aqua) gives its bounds: what a page draws past
    // its area (a grid to the edge, an options sheet's dimming) stops there.
    Item {
        id: clipper
        readonly property var bounds: frame.item && frame.item.bounds !== undefined ? frame.item.bounds : null
        x: bounds ? bounds.x : 0
        y: bounds ? bounds.y : 0
        width: bounds ? bounds.width : page.width
        height: bounds ? bounds.height : page.height
        clip: !!bounds
        FocusScope {
            id: body
            focus: !page.loading
            // Lists in here open their rows in place, and the last of them
            // scrolls up clear of the hints.
            readonly property bool growsLists: Theme.panes
            // The one list of a page of the cross goes the height of the screen.
            property bool flowing: false
            readonly property bool crossesLists: Theme.crossed && !page.bare && Ui.laid(page.width)
            readonly property real footRoom: Theme.bladed ? 12 : 124
            property var menu: null
            visible: !page.loading && !wait.shown
            x: page.area.x - clipper.x
            y: page.area.y - clipper.y
            width: page.area.width
            height: page.area.height
        }
    }
    Item {
        id: waiting
        focus: page.loading
        visible: page.loading || wait.shown
        x: page.area.x
        y: page.area.y
        width: page.area.width
        height: page.area.height
        Keys.onPressed: (event) => {
            if (Buttons.is(event, Buttons.a) && page.loadError && page.onRetry) {
                page.loadError = ""   // the dots again while it tries
                page.onRetry(); event.accepted = true
            } else if (event.key === Buttons.x && page.offline) {
                page.shell.openSettings("network"); event.accepted = true
            } else if (!Buttons.is(event, Buttons.b)) {
                event.accepted = true      // nothing behind the dots takes a press
            }
        }
        Grid {   // the cards to come
            visible: wait.shown && !page.loadError && page.waitCards
            y: page.waitTop
            id: waitGrid
            readonly property var fit: Ui.gridFit(waiting.width, waiting.height - y, Theme.cardGap)
            x: -fit.gapX / 2
            columns: fit.columns
            Repeater {
                model: waitGrid.fit.columns * waitGrid.fit.rows
                Item {
                    width: waitGrid.fit.cellWidth
                    height: waitGrid.fit.cellHeight
                    Placeholder { anchors.centerIn: parent; shape: "card"; width: waitGrid.fit.cardWidth; height: waitGrid.fit.cardHeight }
                }
            }
        }
        Column {   // the rows to come
            visible: wait.shown && !page.loadError && !page.waitCards
            y: page.waitTop
            width: page.listWidth
            spacing: Theme.panes ? 4 : 8
            Repeater {
                model: page.waitRows
                Placeholder { width: parent.width; height: Theme.panes ? 71 : 84; opacity: 1 - index * 0.12 }
            }
        }
        Placeholder {   // the side panel to come
            visible: wait.shown && !Theme.panes && !page.loadError && !page.waitCards && (!!page.aside || page.asideMinHeight > 0)
            shape: "panel"
            x: page.asideX
            y: 0
            width: parent.width - x
            height: Math.min(page.area.height, Math.max(page.asideMinHeight, 420))
        }
        Notice {
            anchors.centerIn: parent
            maxWidth: Math.min(parent.width, Theme.listWidth)
            visible: !!page.loadError
            text: page.offline ? qsTr("You're offline") : qsTr("This page did not load")
            detail: page.offline ? qsTr("Connect to a network, then try again.") : page.loadError
        }
    }
    HintBar {   // over the page's own rows, which pass behind it
        visible: Theme.panes && !page.bare && hints.length > 0
        anchors { right: parent.right; bottom: parent.bottom; rightMargin: rise; bottomMargin: rise }
        areas: Theme.panes && !page.busyScreen
        hints: Theme.panes && !page.bare ? page.shownHints : []
    }
    DetailPanel {
        id: sidePanel
        // The cross: what a row can be set to slides in from the right; what
        // there is to know of it is under its name (XmbRow).
        slides: Theme.crossed && Ui.laid(page.width)
        readonly property bool stays: slides && !choosing && !!(page.aside && (page.aside.qr || page.aside.image)) && !page.loading
        visible: page.hasAside && !page.loading       // (sliding: waiting past the edge)
        x: !slides ? page.area.x + page.asideX : choosing ? page.width - width : stays ? page.area.x + 771 : page.width
        Behavior on x { enabled: sidePanel.slides && !sidePanel.stays; NumberAnimation { duration: Motion.reduced ? 0 : Motion.ms(480); easing.type: Easing.OutExpo } }
        y: slides ? 0 : page.area.y
        width: stays ? page.area.width - 771 : slides ? 640 : page.area.width - page.asideX
        height: slides ? page.height : Math.min(page.area.height, Math.max(implicitHeight, page.asideMinHeight))
        maxHeight: slides ? page.height : page.area.height   // a long one tightens its rows, never runs out of its panel
        detail: page.aside || {}
    }
}
