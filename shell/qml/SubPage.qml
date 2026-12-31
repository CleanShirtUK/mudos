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
    property var hints: [{ button: "b", text: qsTr("Back") }]
    default property alias content: body.data
    property var aside: null
    property var onBack: null
    property bool bare: false
    readonly property int listWidth: aside ? Theme.hubListWidth : (bare ? Math.round(width * 0.48) : Theme.listWidth)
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
    readonly property var shownHints: !loading ? hints
        : (loadError && onRetry ? [{ button: "a", text: qsTr("Try again") }] : [])
          .concat(offline ? [{ button: "x", text: qsTr("Wi-Fi settings") }] : [], [{ button: "b", text: qsTr("Back") }])
    // The usual reason a page can't load, and one the player can mend here.
    readonly property bool offline: !!loadError && !Boot.online
    readonly property rect area: bare ? Qt.rect(0, 0, width, height) : (frame.item ? frame.item.area : Qt.rect(Theme.margin, 192, width - 2 * Theme.margin, 700))

    Keys.onPressed: (event) => {
        if (event.accepted) return
        if (Buttons.is(event, Buttons.b)) {
            if (page.onBack && page.onBack()) { event.accepted = true; return }
            shell.pop(); event.accepted = true
        }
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
                page.shell.push(Qt.resolvedUrl("NetworkPage.qml"), { shell: page.shell }); event.accepted = true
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
            spacing: 8
            Repeater {
                model: page.waitRows
                Placeholder { width: parent.width; height: 84; opacity: 1 - index * 0.12 }
            }
        }
        Placeholder {   // the side panel to come
            visible: wait.shown && !page.loadError && !page.waitCards && (!!page.aside || page.asideMinHeight > 0)
            shape: "panel"
            x: page.listWidth + 48
            width: parent.width - x
            height: Math.min(parent.height, Math.max(page.asideMinHeight, 420))
        }
        Notice {
            anchors.centerIn: parent
            maxWidth: Math.min(parent.width, Theme.listWidth)
            visible: !!page.loadError
            text: page.offline ? qsTr("You're offline") : qsTr("This page did not load")
            detail: page.offline ? qsTr("Connect to a network, then try again.") : page.loadError
        }
    }
    DetailPanel {
        visible: !!page.aside && !page.loading
        x: page.area.x + page.listWidth + 48
        y: page.area.y
        width: page.area.width - page.listWidth - 48
        height: Math.min(page.area.height, Math.max(implicitHeight, page.asideMinHeight))
        detail: page.aside || {}
    }
}
