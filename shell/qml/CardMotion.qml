import QtQuick
import Mudos

// How a card moves (every card: games, store games, View All, categories).
// Chosen, it grows on a spring; with "full" choreography (Liquid) the cards
// either side step aside (with no lean: every move is drawn as a vertical one is),
// and the card enters on the beat (Choreo). Use its parts:
//   CardMotion { id: moves; selected: card.selected; neighbour: card.neighbour; lean: card.lean }
//   scale: moves.scale; transform: moves.transforms; opacity: moves.fade
Item {
    id: moves
    property Item card: parent
    property bool selected: false
    property int neighbour: 0         // -1: the card left of the chosen one, 1: right of it
    property real lean: 0             // the selection's sideways speed, px/s
    property real chosenScale: 1.06
    width: 0; height: 0
    visible: false

    Choreo { id: enter; target: moves.card }
    // A card a view kept and gave another game (GridView.reuseItems) enters
    // as a new one would, on the beat.
    function replay() { if (Motion.inBeat()) enter.play(Motion.sinceBeat()) }
    readonly property real fade: enter.fade
    // Where the entrance has it now, off its place (the lens follows it).
    readonly property real dx: enter.dx
    readonly property real dy: enter.dy

    readonly property var sp: Motion.springs.card
    // The scale, on a spring (Liquid) or eased (the rest): two values, so
    // each keeps its own animation.
    readonly property real want: selected ? chosenScale : (Motion.full && neighbour !== 0 ? 0.98 : 1)
    property real sprung: want
    Behavior on sprung { SpringAnimation { spring: Motion.spring(moves.sp.spring); damping: Motion.damping(moves.sp.damping); epsilon: 0.001 } }
    property real eased: want
    Behavior on eased { NumberAnimation { duration: Theme.fast; easing.type: Easing.OutCubic } }
    readonly property real scale: Motion.full ? sprung : eased

    property real push: Motion.full ? neighbour * 14 : 0
    Behavior on push { SpringAnimation { spring: Motion.spring(moves.sp.spring); damping: Motion.damping(moves.sp.damping); epsilon: 0.1 } }
    // No tilt: every move is drawn as a vertical one is (owner's call,
    // 2026-12-23). Tilted with a sideways selection's speed, the cards' glass
    // refracted the screen out of place: thin bands flying about.
    property real tilt: 0
    Behavior on tilt { SpringAnimation { spring: Motion.spring(2.4); damping: Motion.damping(0.3); epsilon: 0.02 } }
    readonly property Translate pushed: Translate { x: moves.push }
    readonly property Rotation leaning: Rotation {
        origin.x: moves.card ? moves.card.width / 2 : 0
        origin.y: moves.card ? moves.card.height / 2 : 0
        axis { x: 0; y: 1; z: 0 }
        angle: moves.tilt
    }
    readonly property var transforms: [enter.shift, enter.grow, pushed, leaning]
}
