import QtQuick
import Mudos

// The chosen card's ring of glass, one per row or grid, flowing from card to
// card (and from row to row: FlowLens hands over). It carries the focus ring,
// so cards in a view with one leave their own off (card.lensed). Liquid only;
// elsewhere each card draws its own focus. Declare it inside the ListView or
// GridView (it goes into the view's content, so it scrolls with the cards;
// the view's own highlight and scrolling are left as they are):
//   CardLens { id: lens; view: row }
// A delegate that is a slot around its card names it: `property Item lensTarget`.
// Its cards: `lensed: lens.wanted`, `lean: lens.velocity`, and `neighbour`.
FlowLens {
    id: cardLens
    property Item view: null
    // In the view's content, so it scrolls with the cards it wraps.
    parent: view ? view.contentItem : null
    readonly property bool wanted: Theme.surfaceStyle.material === "liquid"
    target: view ? view.currentItem : null
    sub: target && target.lensTarget ? target.lensTarget : null
    shiftX: sub && sub.moveX !== undefined ? sub.moveX : 0
    shiftY: sub && sub.moveY !== undefined ? sub.moveY : 0
    live: wanted && !!view && view.activeFocus && !!target && target.opacity > 0.5
          && (!sub || (sub.visible && sub.opacity > 0.5))
    z: 3
    grow: sub && sub.chosenScale ? sub.chosenScale : 1.06
    pad: 10
    hollow: 13
    radius: Theme.radius + 10
    bevel: 13
    refraction: 70
    aberration: 1.3
    frost: 1
    shine: 1.5
    tint: Theme.fade(Theme.accent, 0.3)
    // The ribbons lean towards the chosen card (Motion.focus).
    onXChanged: if (live) Motion.lookAt(cardLens)
    onYChanged: if (live) Motion.lookAt(cardLens)
    onLiveChanged: { if (live) Motion.lookAt(cardLens); Motion.lensMoving = live && moving }
    onMovingChanged: if (live) Motion.lensMoving = moving
    // The card a page opened now would grow out of.
    readonly property Item chosen: live ? sub || target : null
    onChosenChanged: if (chosen) Motion.chosenCard = chosen
    Component.onDestruction: if (Motion.chosenCard === chosen) Motion.chosenCard = null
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
