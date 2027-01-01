import QtQuick
import Mudos

// The chosen card's focus ring, one per row or grid, going from card to
// card, so cards in a view with one leave their own
// off (card.lensed). Liquid only; elsewhere each card draws its own focus.
// Declare it inside the ListView or GridView (it goes into the view's content,
// so it scrolls with the cards; the view's own highlight and scrolling are
// left as they are):
//   CardLens { id: lens; view: row }
// A delegate that is a slot around its card names it: `property Item lensTarget`.
// Its cards: `lensed: lens.wanted`.
FlowLens {
    id: cardLens
    property Item view: null
    // In the view's content, so it scrolls with the cards it wraps.
    parent: view ? view.contentItem : null
    readonly property bool wanted: Theme.surfaceStyle.material === "liquid" && !Theme.panes
    target: view ? view.currentItem : null
    sub: target && target.lensTarget ? target.lensTarget : null
    shiftY: sub && sub.moveY !== undefined ? sub.moveY : 0
    live: wanted && !!view && view.activeFocus && !!target && target.opacity > 0.5
          && (!sub || (sub.visible && sub.opacity > 0.5))
    z: 3
    grow: sub && sub.chosenScale ? sub.chosenScale : 1.03
    pad: 0
    hollow: 1        // the ring alone, nothing over the card
    radius: Theme.radius
    Connections {
        target: Motion
        function onCued(kind) {
            if (kind === "regroup" && cardLens.live)
                Qt.callLater(() => { if (cardLens.live && cardLens.target) cardLens.begin() })
        }
    }
    FocusRing {
        anchors.fill: parent
        radius: cardLens.radius
    }
}
