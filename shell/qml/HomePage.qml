import QtQuick
import Mudos

// The top level of the console. How it is arranged is the theme's layout
// (Theme.part("Home")): tabs, a dock, blades, a cross of icons, teletext pages.
// Every layout reaches the same five spaces, numbered for showTab:
// 0 Home (installed, recent first), 1 Library, 2 Available, 3 Tools, 4 System.
FocusScope {
    id: page
    property var shell
    function showTab(i) { if (loader.item) loader.item.showTab(i) }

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
