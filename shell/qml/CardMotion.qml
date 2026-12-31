import QtQuick
import Mudos

// How a card moves (every card: games, store games, View All, categories).
// Chosen, it grows a little; the cards round it stay exactly where they are.
// It enters as everything does (Choreo). Use its parts:
//   CardMotion { id: moves; selected: card.selected }
//   scale: moves.scale; transform: moves.transforms; opacity: moves.fade
Item {
    id: moves
    property Item card: parent
    property bool selected: false
    property real chosenScale: 1.03
    width: 0; height: 0
    visible: false

    Choreo { id: enter; target: moves.card }
    // A card a view kept and gave another game (GridView.reuseItems) enters
    // as a new one would, on the beat.
    function replay() { if (Motion.inBeat()) enter.play(Motion.sinceBeat()) }
    readonly property real fade: enter.fade
    // Where the entrance has it now, off its place (the lens follows it).
    readonly property real dy: enter.dy
    readonly property var transforms: [enter.shift]

    scale: selected ? chosenScale : 1
    Behavior on scale { NumberAnimation { duration: Motion.moveTime; easing.type: Motion.curve } }
}
