import QtQuick
import QtQuick.Window
import Mudos

// A piece of liquid glass refracting what is behind it. That is, in order:
//  - the panel it sits on (a solid Glass: a dialog, sheet or menu) when there
//    is one, so a selection on a panel bends the panel, not what the panel
//    covers;
//  - `scene`, when given (a solid Glass passes what was under it as it opened);
//  - the backdrop's scene (Ui.liquidScene: the lines, the hero art and the
//    page's own art, PageArt).
// Where there is no scene in this window (the Guide is a window of its own)
// it falls back to frosted white.
Item {
    id: glass
    property real radius: Math.min(width, height) / 2
    property real bevel: Math.min(24, Math.min(width, height) / 2)
    property real refraction: Theme.t.liquid ? Theme.t.liquid.refraction : 28
    property real aberration: Theme.t.liquid ? Theme.t.liquid.aberration : 0.2
    property real frost: 4
    property real shine: 1
    property color tint: Theme.fade(Theme.palettePrimary, 0.09)
    // A ring of glass, this wide, instead of a whole slab (0: a slab).
    property real hollow: 0
    // A texture to refract instead of the backdrop's, and the item it covers
    // (a solid Glass passes what was under it as it opened, and the stage).
    property Item scene: null
    property Item sceneItem: null
    // It is drawn into a texture of its own rather than on the screen (a Glass
    // that lenses bend in turn): it reads by place, as inside a layer.
    property bool inTexture: false
    // No glass at all: a plain block of `tint`. Glass is for what floats above
    // a page (the tab bar, sheets, dialogs, menus over a game); what is on
    // the page, and what is chosen on it, is flat.
    property bool flat: false
    // Never refract a panel (a solid Glass's own lens).
    property bool seesPanel: true

    // The solid Glass this lens sits on: one beside it or beside one of its
    // parents (dialogs and sheets put the panel first, their rows after it).
    // The nearest wins. Looked for among the panels shown (Ui.liquidPanelList),
    // not among every item around it: a panel coming or going re-ran this in
    // every lens, and reading a panel's properties on items without them was
    // most of a space's first visit (~60 ms).
    readonly property Item panel: {
        const panels = Ui.liquidPanelList
        if (flat || !seesPanel || !panels.length) return null
        let best = null, nearest = 1e9
        for (const k of panels) {
            let from = glass, depth = 0
            for (let p = glass.parent; p && depth < nearest; from = p, p = p.parent, depth++) {
                if (p !== k.parent) continue
                if (k !== from && (!k.lensOwner || k.lensOwner === from || k.lensOwners.indexOf(from) >= 0)) { best = k; nearest = depth }
                break
            }
        }
        return best
    }
    readonly property Item source: panel ? panel.liquidSurface : scene || Ui.liquidScene
    // What the source covers, for reading it by place. Drawn straight on the
    // screen, the lens reads the backdrop's scene at each pixel's own place
    // there, which holds however it is scaled or moved. Drawn anywhere else it
    // cannot: in a layer (shelves draw through a mask for their faded edges) or
    // a texture (inTexture) the pixel's place is that texture's, and a panel's
    // texture or a stage snapshot is not the screen. There it is told where it
    // is on `area` (offset, span), once every frame, after everything has
    // moved and before the frame is drawn: read any earlier, a lens on the
    // move was drawn at its new place with the old one's picture, cropped.
    readonly property bool layered: {
        for (let p = glass.parent; p; p = p.parent)
            if (p.layer && p.layer.enabled) return true
        return false
    }
    readonly property Item area: panel ? panel : scene ? sceneItem
                                 : (layered || inTexture) && Ui.liquidScene ? Ui.liquidScene.sourceItem : null
    readonly property bool live: !!source && source.Window.window === glass.Window.window
    property point offset: Qt.point(0, 0)
    property size span: Qt.size(1, 1)      // the lens's size in `area`'s pixels
    function place() {
        if (!area) return
        const p = glass.mapToItem(area, 0, 0), q = glass.mapToItem(area, width, height)
        if (p.x !== offset.x || p.y !== offset.y) offset = p
        if (q.x - p.x !== span.width || q.y - p.y !== span.height) span = Qt.size(q.x - p.x, q.y - p.y)
    }
    onWidthChanged: place()
    onHeightChanged: place()
    onAreaChanged: place()
    Connections {
        target: glass.area && glass.visible && glass.live ? glass.Window.window : null
        function onAfterAnimating() { glass.place() }
    }

    Loader {   // only in the window whose scene it reads
        anchors.fill: parent
        active: glass.live && !glass.flat
        sourceComponent: lens
    }
    Component {
        id: lens
        ShaderEffect {
            readonly property size size: Qt.size(width, height)
            readonly property real dpr: glass.Window.window ? glass.Window.window.devicePixelRatio : 1
            readonly property size screen: Qt.size((glass.Window.width || 1920) * dpr, (glass.Window.height || 1080) * dpr)
            readonly property real flipY: GraphicsInfo.api === GraphicsInfo.OpenGL ? 1 : 0
            readonly property real radius: glass.radius
            readonly property real bevel: glass.bevel
            readonly property real refraction: glass.refraction
            readonly property real aberration: glass.aberration
            readonly property real frost: glass.frost
            readonly property real shine: glass.shine
            readonly property color tint: glass.tint
            readonly property real hollow: glass.hollow
            // Read by place on `area`, not by screen position.
            readonly property real mapped: glass.area ? 1 : 0
            readonly property point offset: glass.offset
            readonly property size span: glass.span
            readonly property size areaSize: glass.area ? Qt.size(Math.max(1, glass.area.width), Math.max(1, glass.area.height)) : Qt.size(1, 1)
            readonly property var scene: glass.source
            fragmentShader: "qrc:/shaders/liquidglass.frag.qsb"
        }
    }
    Rectangle {
        anchors.fill: parent
        visible: glass.flat && glass.hollow <= 0
        radius: Math.min(glass.radius, height / 2)
        color: glass.tint
    }
    Rectangle {   // without a scene: frosted
        anchors.fill: parent
        visible: !glass.live && !glass.flat
        radius: Math.min(glass.radius, height / 2)
        color: Qt.rgba(0.12, 0.14, 0.18, 0.72)
        border.color: Qt.rgba(1, 1, 1, 0.4)
        Rectangle {
            anchors { left: parent.left; right: parent.right; top: parent.top; margins: 2 }
            height: parent.height * 0.5
            radius: parent.radius
            gradient: Gradient {
                GradientStop { position: 0; color: Qt.rgba(1, 1, 1, 0.22) }
                GradientStop { position: 1; color: Qt.rgba(1, 1, 1, 0) }
            }
        }
    }
}
