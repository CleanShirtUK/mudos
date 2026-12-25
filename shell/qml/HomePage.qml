import QtQuick
import Mudos

// The top level of the console. How it is arranged is the theme's layout
// (Theme.part("Home")): tabs, a dock, blades, a cross of icons, teletext pages.
// Every layout reaches the same six spaces, numbered for showTab:
// 0 Home (installed, recent first), 1 Library, 2 Available, 3 Store,
// 4 Friends, 5 System (with Tools inside it, OBS-05).
FocusScope {
    id: page
    property var shell
    readonly property int systemSpace: 5
    // 6 was System before Tools joined it: still System, for old callers.
    function showTab(i) { if (loader.item) loader.item.showTab(Math.min(i, systemSpace)) }
    readonly property var currentSpace: loader.item && "currentBlade" in loader.item ? loader.item.currentBlade : null

    Loader {
        id: loader
        anchors.fill: parent
        focus: true
        source: Theme.part("Home")
        onStatusChanged: if (status === Loader.Error) console.warn("layout", Theme.layout, "home did not load:", source)
        onLoaded: {
            item.shell = Qt.binding(() => page.shell)
            item.focus = true
            if (page.activeFocus) item.forceActiveFocus()
        }
    }
}
