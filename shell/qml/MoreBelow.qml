import QtQuick
import Mudos

// A small arrow at the foot of a list that goes on below what is shown.
// Hosted outside the list so clip/EdgeFade masks never cut or dim it.
Item {
    id: more
    property Flickable view: null
    property real drop: 14          // how far under the view's foot it hangs
    readonly property point off: view && view.backingOffset !== undefined ? view.backingOffset : Qt.point(0, 0)
    parent: view ? (view.backingHost !== undefined && view.backingHost ? view.backingHost : view.parent) : null
    property bool hidden: false     // the list runs off the screen, which says it
    property bool banded: Theme.bladed   // Blades: the band across the foot is under every list
    visible: !hidden && !banded && !!view && view.visible && view.contentHeight + view.originY - view.contentY > view.height + 4 && !view.atYEnd
    opacity: view ? view.opacity : 0
    x: view ? view.x + off.x + (view.width - width) / 2 : 0
    // Hard-edged: an arrow at one height on every screen, under the list.
    y: !view ? 0 : Theme.panes ? view.y + off.y + view.height + 4 : view.y + off.y + view.height + drop - height
    z: view ? view.z + 5 : 5
    property color color: Theme.text
    property alias font: word.font
    width: Theme.panes ? 36 : word.implicitWidth
    height: Theme.panes ? 36 : word.implicitHeight
    Icon { visible: Theme.panes; name: "more"; size: 36; color: more.color }
    Text {
        id: word
        visible: !Theme.panes
        text: "\u25BE"
        color: more.color
        font.family: Theme.font
        font.pixelSize: Theme.textBody
    }
}
