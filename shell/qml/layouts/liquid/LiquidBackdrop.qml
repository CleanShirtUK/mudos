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

    Timer {
        id: heroDebounce
        interval: 85
        onTriggered: {
            const url = root.pendingHeroUrl
            if (!url) return
            if (root.useSlotB) {
                if (url === root.heroUrlB) return
                root.heroUrlA = url
            } else {
                if (url === root.heroUrlA) return
                root.heroUrlB = url
            }
        }
    }
    onPendingHeroUrlChanged: heroDebounce.restart()
    Component.onCompleted: {
        if (pendingHeroUrl) { heroUrlA = pendingHeroUrl; useSlotB = false }
        if (!Ui.liquidScene) Ui.liquidScene = source
    }
    Component.onDestruction: if (Ui.liquidScene === source) Ui.liquidScene = null

    Item {
        id: scene
        anchors.fill: parent

        ShaderEffect {
            id: lines
            anchors.fill: parent
            property color accent: Theme.palettePrimary
            property color accent2: Theme.paletteAnalogous
            property color accent3: Theme.paletteComplementary
            property color highlight: Theme.paletteHighlight
            property color baseTint: Theme.paletteDeep
            property real t: 0
            property real aspect: Math.max(0.5, width / Math.max(1, height))
            fragmentShader: "qrc:/shaders/liquidlines.frag.qsb"
            NumberAnimation on t {
                from: 0
                to: Math.PI * 2
                duration: 28000
                loops: Animation.Infinite
                running: !Gamescope.gameInFront
                paused: running && !Ui.ambient
            }
        }

        // Double-buffered hero art: never flashes placeholder or snaps abruptly;
        // holds previous hero until the new image is Ready, then crossfades smoothly.
        Item {
            id: heroLayer
            anchors.fill: parent
            // Opaque: art never lets the lines show through it. A page with no
            // art of its own shows the lines; one with art covers it.
            readonly property real targetOpacity: !Ui.liquidHero ? 0.0
                : Ui.pagesOpen > 0 && !Ui.liquidPageArt ? 0.0 : 1.0
            opacity: targetOpacity
            Behavior on opacity { NumberAnimation { duration: 420; easing.type: Easing.InOutCubic } }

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
                    if (status === Image.Ready && root.heroUrlA === root.pendingHeroUrl && root.useSlotB) root.useSlotB = false
                    if (status === Image.Error) { Ui.markArtMissing(root.heroUrlA); root.failures++ }
                }
                Behavior on opacity { NumberAnimation { duration: 460; easing.type: Easing.InOutCubic } }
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
                    if (status === Image.Ready && root.heroUrlB === root.pendingHeroUrl && !root.useSlotB) root.useSlotB = true
                    if (status === Image.Error) { Ui.markArtMissing(root.heroUrlB); root.failures++ }
                }
                Behavior on opacity { NumberAnimation { duration: 460; easing.type: Easing.InOutCubic } }
            }
            Rectangle {   // shaded as it was when the lines showed through it, but solid
                anchors.fill: parent
                z: 2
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
            opacity: page ? page.opacity : 1
            scale: page ? page.scale : 1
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
