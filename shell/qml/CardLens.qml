import QtQuick
import Mudos

// The chosen card's ring of glass, one per row or grid, going from card to
// card. It carries the focus ring, so cards in a view with one leave their own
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
    readonly property bool wanted: Theme.surfaceStyle.material === "liquid"
    target: view ? view.currentItem : null
    sub: target && target.lensTarget ? target.lensTarget : null
    shiftY: sub && sub.moveY !== undefined ? sub.moveY : 0
    live: wanted && !!view && view.activeFocus && !!target && target.opacity > 0.5
          && (!sub || (sub.visible && sub.opacity > 0.5))
    z: 3
    grow: sub && sub.chosenScale ? sub.chosenScale : 1.03
    pad: 8
    hollow: 10
    radius: Theme.radius + 8
    bevel: 10
    refraction: 28
    aberration: 0.3
    frost: 1
    shine: 1.1
    tint: Theme.fade(Theme.accent, 0.3)
    onLiveChanged: Motion.lensMoving = live && moving
    onMovingChanged: if (live) Motion.lensMoving = moving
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
