import QtQuick
import Mudos

// High-contrast warm glowing flowing lines (seamless shader, zero reset seam)
// with a silky double-buffered hero crossfade for the focused game on Home.
Item {
    id: root
    // The first art not known to fail (Ui.missingArt): a 404 is asked for once
    // a session, then the next kind of art is used.
    property int failures: 0
    property string pendingHeroUrl: {
        failures
        const g = Ui.liquidHero
        if (!g || !g.art) return ""
        return [g.art.hero, g.art.landscape, g.art.cover].find(u => u && !Ui.artMissing(u)) || ""
    }
    property bool useSlotB: false
    property string heroUrlA: ""
    property string heroUrlB: ""

    function commitHero() {
        if (heroDebounce.running) return
        const url = root.pendingHeroUrl
        if (!url) return
        if (root.useSlotB) {
            if (url === root.heroUrlB) return
            if (heroA.opacity > 0.01) return
            // The hidden slot may hold this art already (A, B, back to A): the
            // source does not change, no status comes, so show it now.
            root.heroUrlA = url
            if (heroA.status === Image.Ready) root.useSlotB = false
        } else {
            if (url === root.heroUrlA) return
            if (heroB.opacity > 0.01) return
            root.heroUrlB = url
            if (heroB.status === Image.Ready) root.useSlotB = true
        }
    }

    Timer {
        id: heroDebounce
        interval: 260
        onTriggered: root.commitHero()
    }
    onPendingHeroUrlChanged: heroDebounce.restart()
    Component.onCompleted: {
        if (pendingHeroUrl) { heroUrlA = pendingHeroUrl; useSlotB = false }
        claimScene()
    }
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

        ShaderEffect {
            id: lines
            anchors.fill: parent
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
        }

        // Double-buffered hero art: never flashes placeholder or snaps abruptly;
        // holds previous hero until the new image is Ready, then crossfades smoothly.
        Item {
            id: heroLayer
            anchors.fill: parent
            // Opaque: art never lets the lines show through it. A page with no
            // art of its own shows the lines; one with art covers it.
            // A page over it takes it away (its own art comes in after: below).
            readonly property bool activeReady: root.useSlotB ? heroB.status === Image.Ready : heroA.status === Image.Ready
            readonly property real targetOpacity: !Ui.liquidHero || Motion.booting || Ui.pagesOpen > 0 || !activeReady ? 0.0 : 1.0
            opacity: targetOpacity
            Behavior on opacity { NumberAnimation { duration: Motion.ms(180); easing.type: Motion.curve } }

            Image {
                id: heroA
                anchors.fill: parent
                source: root.heroUrlA
                fillMode: Image.PreserveAspectCrop
                asynchronous: true
                cache: true
                sourceSize: Qt.size(1920, 1080)
                // The incoming art fades in on top; the outgoing stays whole
                // under it until covered, so nothing shows through between.
                z: root.useSlotB ? 0 : 1
                opacity: status !== Image.Ready ? 0.0 : !root.useSlotB || heroB.opacity < 1 ? 1.0 : 0.0
                onStatusChanged: {
                    if (status === Image.Ready && root.heroUrlA === root.pendingHeroUrl && root.useSlotB
                            && !heroDebounce.running)
                        root.useSlotB = false
                    if (status === Image.Error) { Ui.markArtMissing(root.heroUrlA); root.failures++ }
                }
                onOpacityChanged: if (opacity === 0) root.commitHero()
                Behavior on opacity { NumberAnimation { duration: Motion.ms(180); easing.type: Motion.curve } }
            }
            Image {
                id: heroB
                anchors.fill: parent
                source: root.heroUrlB
                fillMode: Image.PreserveAspectCrop
                asynchronous: true
                cache: true
                sourceSize: Qt.size(1920, 1080)
                z: root.useSlotB ? 1 : 0
                opacity: status !== Image.Ready ? 0.0 : root.useSlotB || heroA.opacity < 1 ? 1.0 : 0.0
                onStatusChanged: {
                    if (status === Image.Ready && root.heroUrlB === root.pendingHeroUrl && !root.useSlotB
                            && !heroDebounce.running)
                        root.useSlotB = true
                    if (status === Image.Error) { Ui.markArtMissing(root.heroUrlB); root.failures++ }
                }
                onOpacityChanged: if (opacity === 0) root.commitHero()
                Behavior on opacity { NumberAnimation { duration: Motion.ms(180); easing.type: Motion.curve } }
            }
            Rectangle {   // shaded as it was when the lines showed through it, but solid
                anchors.fill: parent
                z: 3
                color: Qt.rgba(0, 0, 0, 0.28)
            }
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
        Rectangle {   // Home's shade on Friends and System (LiquidHome)
            anchors.fill: parent
            opacity: Ui.liquidShade && !Ui.liquidPageArt ? 1 : 0
            Behavior on opacity { NumberAnimation { duration: Theme.normal } }
            color: Theme.fade(Theme.scrim, 0.38)
            z: 2
        }
        Rectangle {   // a sub-page's veil (LiquidFrame), moving as its page moves
            anchors.fill: parent
            visible: !!Ui.liquidVeil
            opacity: Ui.liquidVeil ? Ui.liquidVeil.opacity : 0
            color: Qt.rgba(0.03, 0.02, 0.04, 0.42)
            z: 2
        }

        // Subtle readability gradient so foreground glass and text stay crisp
        Rectangle {
            anchors.fill: parent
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
