import QtQuick
import Mudos

// A hard-edged screen whose categories are pages (Panes): the open one's page,
// drawn bare, is the right pane. Settings is one, and so are a game's own
// screens and the in-game menu. `props` go to every page; `pages` is
// [{ key, text, page, props }].
FocusScope {
    id: view
    property var shell
    property alias title: pane.title
    property var pages: []
    property string at: pages.length ? pages[0].key : ""
    property var props: ({})
    property alias over: pane.over
    property alias backLeaves: pane.backLeaves
    property alias side: pane.side
    property alias tabs: pane.tabs
    readonly property Item page: loader.item
    readonly property var entry: pages.find(p => p.key === at) || null
    property string row: ""            // opened at this row of it, once it has rows
    onEntryChanged: if (entry && shown !== entry.key) show()
    onShellChanged: if (entry && shown !== entry.key) show()
    property var shown: null
    Component.onCompleted: if (entry) show()
    function show() {
        if (!shell) return       // a page needs it as it is made
        const e = entry
        shown = e.key
        loader.setSource(Qt.resolvedUrl(e.page), Object.assign({ shell: view.shell, bare: true }, view.props, e.props || {}))
    }
    // To a category, or to one row of it, from elsewhere.
    function open(key, rowKey) {
        row = rowKey || ""
        if (key && pages.some(p => p.key === key)) at = key
        if (row) { pane.enter(); Qt.callLater(finder.restart) } else if (key) pane.enter(); else pane.toCategories()
    }
    function turn(by) { pane.turn(by) }
    function toList() { pane.toCategories() }
    Timer {   // the page's rows come with its first answer
        id: finder
        property int tries: 0
        interval: 60
        onTriggered: {
            const m = loader.item && loader.item.rowMenu ? loader.item.rowMenu : null
            if (m && m.openAt(view.row) || ++tries > 60) { tries = 0; view.row = "" }
            else restart()
        }
    }
    PaneView {
        id: pane
        anchors.fill: parent
        focus: true
        rows: view.pages
        at: view.at
        // Its category's name, unless the page is deeper in (a conversation, a form).
        heading: loader.item && loader.item.paneTitle || (view.entry ? view.entry.text : "")
        detail: loader.item && loader.item.detail || ""
        hints: loader.item ? loader.item.shownHints || loader.item.hints || [] : []
        onOpened: key => view.at = key
        Loader {
            id: loader
            anchors.fill: parent
            focus: true
            onLoaded: item.focus = true
        }
    }
}
