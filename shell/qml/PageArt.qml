import QtQuick
import QtQuick.Controls
import Mudos

// A page's own background: its game art, the shading over it and any panel
// drawn on it under the page's glass. It fills the page, behind the rest.
// Under Liquid, the backdrop draws it into the scene the glass refracts
// (Ui.liquidPageArt) while the page is on screen, so a lens on the page bends
// the art behind it, not the backdrop the art covers.
Item {
    id: art
    required property Item owner
    // Under Liquid: hero art is drawn whole and dimmed, never see-through.
    readonly property bool liquid: !!Ui.liquidScene
    parent: owner
    anchors.fill: parent
    z: -1

    // On screen: the top page, or one moving in or out.
    readonly property bool showing: !owner ? false
        : owner.StackView.view ? owner.StackView.status !== StackView.Inactive : owner.visible
    function claim() {
        if (showing) Ui.liquidPageArt = art
        else if (Ui.liquidPageArt === art) Ui.liquidPageArt = null
    }
    onShowingChanged: claim()
    Component.onCompleted: claim()
    Component.onDestruction: if (Ui.liquidPageArt === art) Ui.liquidPageArt = null
}
