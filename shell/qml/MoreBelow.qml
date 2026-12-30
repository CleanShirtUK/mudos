import QtQuick
import Mudos

// A small arrow at the foot of a list that goes on below what is shown.
// Hosted outside the list so clip/EdgeFade masks never cut or dim it.
Text {
    property Flickable view: null
    property real drop: 14          // how far under the view's foot it hangs
    readonly property point off: view && view.backingOffset !== undefined ? view.backingOffset : Qt.point(0, 0)
    parent: view ? (view.backingHost !== undefined && view.backingHost ? view.backingHost : view.parent) : null
    visible: !!view && view.visible && view.contentHeight + view.originY - view.contentY > view.height + 4 && !view.atYEnd
    opacity: view ? view.opacity : 0
    x: view ? view.x + off.x + (view.width - width) / 2 : 0
    y: view ? view.y + off.y + view.height + drop - height : 0
    z: view ? view.z + 5 : 5
    text: "\u25BE"
    color: Theme.text
    font.family: Theme.font
    font.pixelSize: Theme.textBody
}
