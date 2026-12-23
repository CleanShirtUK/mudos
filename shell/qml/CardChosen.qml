import QtQuick
import Mudos

// What only the chosen card shows: the sheen across it (Liquid) and the
// focus ring (where the view draws no lens). Made only while it is chosen,
// and the sheen until it has faded off: a view makes many cards at once (a
// grid opening, a chip change) and these are never seen on the rest.
//   CardChosen { anchors.fill: parent; selected: card.selected; lensed: card.lensed; lean: card.lean }
Item {
    id: extras
    property bool selected: false
    property bool lensed: false
    property real lean: 0
    property real radius: Theme.radius

    property bool fading: false
    onSelectedChanged: if (!selected && sheen.item) { fading = true; fadeOff.restart() }
    // Kept while the sheen eases out (CardSheen: strength over Theme.normal).
    Timer { id: fadeOff; interval: Theme.normal + 80; onTriggered: extras.fading = false }
    Loader {
        id: sheen
        anchors.fill: parent
        active: extras.selected || extras.fading
        sourceComponent: CardSheen {
            selected: extras.selected
            lensed: extras.lensed
            lean: extras.lean
            radius: extras.radius
        }
    }
    Loader {
        anchors.fill: parent
        active: extras.selected && !extras.lensed
        sourceComponent: FocusRing { anchors.fill: parent; radius: extras.radius }
    }
}
