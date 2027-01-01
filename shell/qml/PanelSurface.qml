import QtQuick
import Mudos
import "layouts/blades" as Blades
import "layouts/xmb"

// What a dialog, a sheet or a menu is on: glass, a hard-edged block, or, on
// Blades, silver, with dark words as on its pages.
Item {
    id: panel
    property real radius: Theme.radiusLarge
    property bool solid: true
    // Off: lays out what is on it but draws no panel (its owner does).
    property bool drawn: true
    // "left" or "right": a sheet at that side of the screen. Hard-edged, it is
    // flush with the screen (`flush`: its owner leaves no gap) with one line
    // down its inner edge; else a panel like any other.
    property string side: ""
    readonly property bool flush: Theme.hard && side !== ""
    readonly property bool blade: Theme.bladed
    readonly property bool dusk: Theme.crossed && side === "right"     // full height, dark, the screen fading into it
    readonly property bool sheet: blade && side === "right"     // full height, with a band at its top and foot

    // Liquid: the panel as drawn, for a selection on it to bend (LiquidGlass).
    readonly property Item liquidSurface: blade ? null : panelGlass.liquidSurface
    readonly property bool backsContent: true   // lists on it need no backing (Backing.qml)
    Glass {
        id: panelGlass
        anchors.fill: parent
        visible: !panel.blade && panel.drawn && !panel.flush && !panel.dusk
        radius: panel.radius
        solid: panel.solid
        // Kept out of the picture of the screen it takes as it opens (Liquid):
        // a panel filling its parent is that dialog's backing, its text
        // beside it in the parent; otherwise its content is inside it.
        covers: panel.parent && panel.width >= panel.parent.width && panel.height >= panel.parent.height
                ? panel.parent : panel
    }
    Rectangle {
        visible: panel.flush && panel.drawn
        anchors.fill: parent
        color: Theme.glass
        Rectangle {
            x: panel.side === "left" ? parent.width - width : 0
            width: Theme.edge
            height: parent.height
            color: Theme.glassRim
        }
    }
    XmbDusk { visible: panel.dusk && panel.drawn; anchors.fill: parent }
    Loader {   // Blades: a sheet of silver, or a card of it
        anchors.fill: parent
        active: panel.blade && panel.drawn
        sourceComponent: panel.sheet ? sheetOfIt : cardOfIt
    }
    Component {
        id: sheetOfIt
        Item {
            Blades.BladePage { anchors.fill: parent; tint: "#c9ccce"; swirl: 0; headY: 132; footY: height - 128 }
            Blades.BladeEdge { rightSide: true; inner: -46; strip: 50; bulge: 26; reach: 130; alone: true; height: parent.height; tabTop: 190; glow: "#9aa0a3" }
        }
    }
    Component {
        id: cardOfIt
        Rectangle {
            radius: panel.radius
            gradient: Gradient {
                GradientStop { position: 0; color: "#e9ebec" }
                GradientStop { position: 1; color: "#c3c7ca" }
            }
            border.width: 2
            border.color: Qt.rgba(0, 0, 0, 0.55)
            Rectangle { anchors { fill: parent; margins: 2 } radius: parent.radius - 2; color: "transparent"; border.width: 2; border.color: Qt.rgba(1, 1, 1, 0.7) }
        }
    }
}
