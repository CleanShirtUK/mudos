import QtQuick
import Mudos

// A small arrow at the foot of a list that goes on below what is shown.
// Rows are never cut (Ui.fits), so nothing else says so.
Text {
    property Flickable view: null
    property real drop: 14          // how far under the view's foot it hangs
    parent: view
    visible: !!view && view.contentHeight + view.originY - view.contentY > view.height + 4 && !view.atYEnd
    anchors { horizontalCenter: parent ? parent.horizontalCenter : undefined; bottom: parent ? parent.bottom : undefined; bottomMargin: -drop }
    z: 5
    text: "\u25BE"
    color: Theme.text
    font.family: Theme.font
    font.pixelSize: Theme.textBody
}
