import QtQuick
import Mudos

// What only the chosen card shows: the focus ring, where the view draws no
// lens. Made only while it is chosen: a view makes many cards at once (a grid
// opening, a chip change) and it is never seen on the rest.
//   CardChosen { anchors.fill: parent; selected: card.selected; lensed: card.lensed }
Item {
    id: extras
    property bool selected: false
    property bool lensed: false
    property real radius: Theme.radius

    Loader {
        anchors.fill: parent
        active: extras.selected && !extras.lensed
        sourceComponent: FocusRing { anchors.fill: parent; radius: extras.radius }
    }
}
