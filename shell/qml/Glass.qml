import QtQuick
import Mudos

// The surface material: translucent, lit from above, with a rim. Dense enough
// to read text on over any artwork; `light` for over the plain backdrop.
// From the theme (Theme.surfaceStyle, Theme.shape): colours, shine, rim,
// rounded or chamfered corners, corner brackets, an accent line on top.
Item {
    id: glass
    property bool light: false
    // Opaque underneath: for dialogs over busy screens, where text behind the
    // panel would otherwise show through its glass.
    property bool solid: false
    property real radius: Theme.radiusLarge
    // Only informs (a side panel, a message): with panes, no box at all, its
    // words sit on the page.
    property bool quiet: false
    readonly property int rimWidth: style.rimWidth
    property bool bare: false      // its owner draws what it is on
    readonly property bool open: (quiet && Theme.panes || bare) && !solid
    readonly property var style: Theme.surfaceStyle
    readonly property bool chamfer: Theme.shape.corner === "chamfer"
    readonly property color fill: light ? style.fillLight : style.fill

    // Liquid glass (surface.material "liquid"): refracts the scene behind.
    readonly property bool liquid: style.material === "liquid"
    // A solid panel (a dialog, sheet or menu) over the console's screens
    // refracts what is under it: the page, its art and cards, not only the
    // backdrop. As it opens, the screen without it (`covers` hidden for that
    // one frame) is kept, and that is what it bends. Lenses on it (the
    // selection) bend the panel itself (liquidSurface).
    property Item covers: parent
    // A panel that is not solid can still be the thing lenses on it bend
    // (a menu's backing): `lensOwner` is the one item whose lenses read it.
    property Item lensOwner: null
    // Others beside it whose lenses read it too (a chip bar on a grid's panel).
    property var lensOwners: []
    // Something to read can sit on this: lists inside it need no backing.
    readonly property bool backsContent: true
    readonly property bool overStage: liquid && solid && !!Ui.liquidStage
                                      && Ui.liquidStage.Window.window === glass.Window.window
    readonly property bool hostsLenses: overStage
    readonly property Item liquidSurface: hostsLenses ? surface : null
    readonly property bool countedPanel: !!liquidSurface && visible
    onCountedPanelChanged: { Ui.liquidPanels += countedPanel ? 1 : -1; Ui.panelShown(glass, countedPanel) }
    Component.onDestruction: if (countedPanel) { Ui.liquidPanels -= 1; Ui.panelShown(glass, false) }
    function capture() {
        if (!overStage || !visible) return
        hider.sourceItem = covers
        beneath.scheduleUpdate()
        unhide.restart()
    }
    Timer {   // should the picture never be taken, the panel still shows
        id: unhide
        interval: 250
        onTriggered: hider.sourceItem = null
    }
    onVisibleChanged: if (visible) capture()
    onOverStageChanged: capture()
    ShaderEffectSource {   // the screen under the panel, as it opened
        id: beneath
        // Kept out of the panel (hidden while it is taken) and drawn, though
        // not seen: a texture is only made for something in the scene.
        parent: glass.overStage && glass.Window.window ? glass.Window.window.contentItem : glass
        // (Fully transparent things are left out of the scene: nearly so.)
        width: 1
        height: 1
        opacity: 0.001
        // Only while the panel is shown: each is a picture of the whole screen.
        visible: glass.overStage && glass.visible
        sourceItem: visible ? Ui.liquidStage : null
        live: false
        recursive: true
        // At the window's pixels, not the stage's: lenses drawn into it read
        // the scene by screen position, and the stage (scaled to fit) is the
        // window's size only at 1920x1080 (the Deck's is 1920x1200).
        readonly property real dpr: glass.Window.window ? glass.Window.window.devicePixelRatio : 1
        textureSize: glass.Window.window ? Qt.size(Math.round(glass.Window.width * dpr), Math.round(glass.Window.height * dpr))
                                         : Qt.size(0, 0)
        onScheduledUpdateCompleted: hider.sourceItem = null
    }
    ShaderEffectSource {   // keeps the panel out of that picture
        id: hider
        visible: false
        hideSource: true
        live: false
    }
    LiquidGlass {
        id: lens
        flat: !glass.solid
        visible: glass.liquid && !glass.open
        anchors.fill: parent
        radius: glass.radius
        frost: 9
        tint: glass.solid ? Qt.rgba(0.05, 0.05, 0.07, 0.90) : Ui.liquidPanelShade   // dense enough to read on anywhere
        seesPanel: !glass.solid
        inTexture: glass.hostsLenses   // `surface` draws it
        scene: glass.overStage ? beneath : null
        sceneItem: Ui.liquidStage
    }
    ShaderEffectSource {   // the panel as drawn, for lenses on it to bend
        id: surface
        anchors.fill: parent
        visible: glass.hostsLenses
        sourceItem: glass.hostsLenses ? lens : null
        hideSource: true
    }
    Rectangle {
        visible: glass.solid && !glass.chamfer && !glass.liquid
        anchors.fill: parent
        radius: glass.radius
        color: Theme.bladed ? "#c9cdd0" : Theme.background
    }
    ChamferRect {
        visible: glass.solid && glass.chamfer && !glass.liquid
        anchors.fill: parent
        cut: glass.radius
        fill: Theme.background
    }
    Rectangle {
        id: round
        visible: !glass.chamfer && !glass.liquid && !glass.open
        anchors.fill: parent
        radius: glass.radius
        color: glass.fill
        border.width: glass.rimWidth
        border.color: glass.style.rim
        Rectangle {   // light falling on the top edge
            visible: glass.style.shineDepth > 0
            anchors.fill: parent
            anchors.margins: round.border.width
            radius: Math.max(0, round.radius - round.border.width)
            gradient: Gradient {
                GradientStop { position: 0.0; color: glass.style.shine }
                GradientStop { position: glass.style.shineDepth; color: "transparent" }
            }
        }
    }
    ChamferRect {
        visible: glass.chamfer && !glass.liquid && !glass.open
        anchors.fill: parent
        cut: glass.radius
        stops: [Qt.tint(glass.fill, glass.style.shine), glass.fill, glass.fill, glass.fill]
        positions: [0, Math.max(0.01, glass.style.shineDepth), 0.5, 1]
        stroke: glass.style.rim
        strokeWidth: glass.style.rimWidth
    }
    Rectangle {   // accent line along the top
        visible: glass.style.accentLine > 0
        anchors { left: parent.left; right: parent.right; top: parent.top
                  leftMargin: glass.chamfer ? glass.radius + 8 : glass.radius; rightMargin: glass.radius }
        height: glass.style.accentLine
        color: Theme.accent
    }
    Brackets {
        visible: glass.style.brackets > 0
        anchors { fill: parent; margins: -4 }
        size: glass.style.brackets
        color: Theme.fade(Theme.accent, 0.9)
    }
}
