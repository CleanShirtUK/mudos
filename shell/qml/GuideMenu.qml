import QtQuick
import Mudos

// The in-game menu, drawn by gamescope over the (frozen) game, in the theme's
// layout (Theme.part("Guide")).
FocusScope {
    id: root
    property var shell
    property var game: ({})

    Loader {
        id: loader
        anchors.fill: parent
        focus: true
        source: Theme.part("Guide")
        onLoaded: {
            item.shell = Qt.binding(() => root.shell)
            item.game = Qt.binding(() => root.game || ({}))
            item.focus = true
            if (root.activeFocus) item.forceActiveFocus()
        }
    }
}
