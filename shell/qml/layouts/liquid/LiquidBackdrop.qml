import QtQuick
import Mudos

// Behind every screen without game art: flat, so what is on it has a front and
// a back. The flavour's flowing lines are the boot's alone: they fade away as
// the console opens. Also the scene glass over the page bends (Ui.liquidScene).
Item {
    id: root
    Component.onCompleted: claimScene()
    Component.onDestruction: if (Ui.liquidScene === source) Ui.liquidScene = null
    // The scene every lens reads is the one on screen: a hidden backdrop
    // (the BC-250 test screen's, made at start) took it first, so all the
    // glass bent its bare lines, never the art, and it kept rendering.
    function claimScene() {
        if (root.visible) { if (Ui.liquidScene !== source) Ui.liquidScene = source }
        else if (Ui.liquidScene === source) Ui.liquidScene = null
    }
    onVisibleChanged: claimScene()
    // A page with art: it fades in over the lines as their light dies. Back
    // from it, the lines come back.
    property real artIn: 0
    property bool hadArt: false
    NumberAnimation { id: artArrives; target: root; property: "artIn"; to: 1; duration: Motion.settleTime; easing.type: Motion.curve }
    Connections {
        target: Ui
        enabled: root.visible
        function onLiquidPageArtChanged() {
            const has = !!Ui.liquidPageArt
            if (has === root.hadArt) return
            root.hadArt = has
            if (has) { root.artIn = 0; Motion.lines("out"); artArrives.restart() }
            else { artArrives.stop(); root.artIn = 0; if (!Motion.booting) Motion.lines("in") }
        }
    }
    Connections {
        target: Ui
        function onLiquidSceneChanged() { if (!Ui.liquidScene && root.visible) root.claimScene() }
    }

    Item {
        id: scene
        anchors.fill: parent

        Rectangle { anchors.fill: parent; color: Theme.background }
        ShaderEffect {
            id: lines
            anchors.fill: parent
            opacity: Motion.booting ? 1 : 0
            visible: opacity > 0
            Behavior on opacity { NumberAnimation { duration: Motion.ms(500); easing.type: Motion.curve } }
            // Each space has its own shade of the flavour (Motion.hue).
            property real hue: Motion.hue
            Behavior on hue { NumberAnimation { duration: Motion.ms(300); easing.type: Motion.curve } }
            function turn(c) { return Qt.hsla((c.hslHue + hue + 1) % 1, c.hslSaturation, c.hslLightness, 1) }
            property color accent: turn(Theme.palettePrimary)
            property color accent2: turn(Theme.paletteAnalogous)
            property color accent3: turn(Theme.paletteComplementary)
            property color highlight: turn(Theme.paletteHighlight)
            property color baseTint: turn(Theme.paletteDeep)
            property real t: linesClock.value
            property real aspect: Math.max(0.5, width / Math.max(1, height))
            // A change of space (Motion): the ribbons drift that way a little.
            property real flow: Motion.flow
            Behavior on flow { NumberAnimation { duration: Motion.ms(600); easing.type: Motion.curve } }
            property real surge: 0
            property real front: -1
            property real frontAmp: 0
            property real reveal: Motion.reveal
            Behavior on reveal { NumberAnimation { duration: Motion.ms(Motion.booting ? 1100 : 900); easing.type: Easing.InOutSine } }
            SequentialAnimation {
                id: surging
                NumberAnimation { target: lines; property: "surge"; to: Motion.surge; duration: Motion.ms(160); easing.type: Motion.curve }
                NumberAnimation { target: lines; property: "surge"; to: 0; duration: Motion.ms(1500); easing.type: Easing.OutCubic }
            }
            // A crest crosses the screen, left to right (the boot, a launch).
            SequentialAnimation {
                id: cresting
                PropertyAction { target: lines; property: "frontAmp"; value: 1 }
                NumberAnimation { target: lines; property: "front"; from: -0.15; to: 1.15; duration: Motion.ms(760); easing.type: Easing.InOutSine }
                PropertyAction { target: lines; property: "front"; value: -1 }
                PropertyAction { target: lines; property: "frontAmp"; value: 0 }
            }
            Connections {
                target: Motion
                function onSurgeCountChanged() { surging.restart() }
                function onFrontAtChanged() { cresting.restart() }
            }
            fragmentShader: "qrc:/shaders/liquidlines.frag.qsb"
            // One loop every 28 s; eases to a stop when idle, and back.
            AmbientClock { id: linesClock; rate: Math.PI * 2 / 28; period: Math.PI * 2; pace: Motion.linePace }
            property real light: Motion.lineLight
            // Full only behind the boot screen: under a page they are a
            // background, faint enough to read over.
            property real quiet: Motion.booting ? 0 : 1
            Behavior on quiet { NumberAnimation { duration: Motion.ms(900); easing.type: Motion.curve } }
        }

        // The page's own art (PageArt), drawn here instead of on the page so
        // it is in the scene the page's glass refracts. It moves as the page
        // moves in and out.
        ShaderEffectSource {
            readonly property Item page: Ui.liquidPageArt ? Ui.liquidPageArt.parent : null
            anchors.fill: parent
            visible: !!sourceItem
            sourceItem: Ui.liquidPageArt
            hideSource: true
            live: !Gamescope.gameInFront
            // Still: it does not move with the page. It fades in as
            // the lines go dark (Motion.lines("out")), and out as the page goes.
            opacity: root.artIn * (page ? page.opacity : 1)
            z: 2
        }
        Rectangle {   // over art, for the words on it
            anchors.fill: parent
            visible: !!Ui.liquidPageArt
            z: 3
            gradient: Gradient {
                GradientStop { position: 0.0; color: Qt.rgba(0, 0, 0, 0.24) }
                GradientStop { position: 0.55; color: Qt.rgba(0, 0, 0, 0.14) }
                GradientStop { position: 1.0; color: Qt.rgba(0, 0, 0, 0.58) }
            }
        }
    }

    ShaderEffectSource {
        id: source
        sourceItem: scene
        live: !Gamescope.gameInFront
        hideSource: false
        visible: false
    }
}
