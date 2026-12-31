import QtQuick
import Mudos

// Single-view Appearance page matching Mudos's settings layout: a MenuList on
// the left (Theme + Style rows) and a live contextual Glass preview panel on
// the right showing the theme screenshot, clean colour swatch grid, or concise
// help for motion and sounds.
SubPage {
    id: page
    title: qsTr("Appearance")
    hints: {
        const sel = menu.selected
        const done = { button: "b", text: qsTr("Done") }
        if (!sel) return [done]
        if (sel.kind === "theme")
            return sel.themeData && sel.themeData.id === Themes.current
                ? [done]
                : [{ button: "a", text: qsTr("Use theme") }, done]
        if (sel.kind === "colour")
            return [{ button: "lr", text: qsTr("Change colour") }, done]
        if (sel.kind === "soundLevel")
            return Sounds.enabled ? [{ button: "lr", text: qsTr("Adjust") }, done] : [done]
        return [{ button: "a", text: qsTr("Change") }, done]
    }

    readonly property var levels: [0.25, 0.4, 0.6, 0.8, 1.0]
    readonly property int flavourIndex: Math.max(0, Theme.flavours.findIndex(f => f.id === Theme.currentFlavour.id))
    readonly property var activeTheme: Themes.available.find(t => t.id === Themes.current) || ({})
    readonly property var shownTheme: menu.selected && menu.selected.kind === "theme" && menu.selected.themeData
        ? menu.selected.themeData
        : page.activeTheme
    readonly property bool shownInUse: !!(shownTheme && shownTheme.id && shownTheme.id === Themes.current)
    readonly property string selectedKind: menu.selected ? (menu.selected.kind || "") : "theme"

    function stepFlavour(dir) {
        const list = Theme.flavours
        if (!list || list.length <= 1) return
        const next = (page.flavourIndex + dir + list.length) % list.length
        Theme.flavour = list[next].id
    }
    function stepSoundLevel(dir) {
        if (!Sounds.enabled) return
        let idx = page.levels.findIndex(l => l >= Sounds.level - 0.001)
        if (idx < 0) idx = page.levels.length - 1
        const next = Math.max(0, Math.min(page.levels.length - 1, idx + dir))
        Sounds.level = page.levels[next]
    }
    function cycleSoundLevel() {
        if (!Sounds.enabled) return
        const i = page.levels.findIndex(l => l >= Sounds.level - 0.001)
        Sounds.level = page.levels[(i + 1) % page.levels.length]
    }

    MenuList {
        id: menu
        focus: true
        anchors { left: parent.left; top: parent.top; bottom: parent.bottom }
        width: Theme.hubListWidth
        items: {
            const rows = [{ heading: qsTr("Theme") }]
            for (let i = 0; i < Themes.available.length; i++) {
                const t = Themes.available[i]
                rows.push({
                    kind: "theme",
                    themeData: t,
                    text: t.name,
                    detail: t.id === Themes.current ? qsTr("In use") : "",
                    action: () => { Themes.current = t.id }
                })
            }
            rows.push({ heading: qsTr("Style") })
            if (Theme.flavours.length > 1) {
                rows.push({
                    kind: "colour",
                    text: qsTr("Accent colour"),
                    detail: Theme.currentFlavour.name,
                    swatch: Theme.currentFlavour.color,
                    adjust: dir => page.stepFlavour(dir),
                    action: () => page.stepFlavour(1)
                })
            }
            rows.push({
                kind: "motion",
                text: qsTr("Motion"),
                detail: Motion.reduced ? qsTr("Reduced") : qsTr("Full"),
                adjust: _ => { Motion.reduced = !Motion.reduced },
                action: () => { Motion.reduced = !Motion.reduced }
            })
            rows.push({
                kind: "sounds",
                text: qsTr("Sounds"),
                detail: Sounds.enabled ? qsTr("On") : qsTr("Off"),
                adjust: _ => { Sounds.enabled = !Sounds.enabled },
                action: () => { Sounds.enabled = !Sounds.enabled }
            })
            rows.push({
                kind: "soundLevel",
                text: qsTr("Sound level"),
                enabled: Sounds.enabled,
                detail: qsTr("%1%").arg(Format.number(Math.round(Sounds.level * 100))),
                level: Sounds.level,
                adjust: dir => page.stepSoundLevel(dir),
                action: () => page.cycleSoundLevel()
            })
            return rows
        }
        Component.onCompleted: {
            const idx = items.findIndex(r => r.kind === "theme" && r.themeData && r.themeData.id === Themes.current)
            if (idx >= 0) currentIndex = idx
        }
    }

    // Contextual live preview card matching DetailPanel's geometry and material.
    Glass {
        id: previewCard
        light: true
        x: Theme.hubListWidth + 48
        y: 0
        width: Math.max(0, parent.width - x)
        height: Math.min(parent.height, previewCol.height + 64)
        Behavior on height {
            enabled: Motion.full && previewCard.visible
            NumberAnimation { id: cardSizing; duration: Motion.moveTime; easing.type: Motion.curve }
        }
        clip: cardSizing.running || previewCol.height + 64 > previewCard.height

        property real contentOpacity: 1
        property string shownKey: ""
        readonly property string nextKey: (page.shownTheme.id || "") + "|" + page.selectedKind
        onNextKeyChanged: {
            if (shownKey !== "" && Motion.full) contentFade.restart()
            shownKey = nextKey
        }
        NumberAnimation {
            id: contentFade
            target: previewCard
            property: "contentOpacity"
            from: 0.25
            to: 1
            duration: Motion.settleTime
            easing.type: Motion.curve
        }

        Column {
            id: previewCol
            x: 32
            y: 32
            width: Math.max(0, parent.width - 64)
            spacing: 24
            opacity: previewCard.contentOpacity

            // 16:10 hero theme screenshot kept at exact aspect so the full nav bar shows.
            Item {
                id: shotFrame
                anchors.horizontalCenter: parent.horizontalCenter
                height: Math.min(Math.round(previewCol.width * 10 / 16), Math.max(180, Math.round(page.area.height * 0.60)))
                width: Math.min(previewCol.width, Math.round(height * 16 / 10))
                readonly property color bg: page.shownTheme.background || "#101418"
                readonly property color raised: page.shownTheme.surface || Qt.lighter(bg, 1.6)
                readonly property color accent: page.shownInUse ? Theme.accent : (page.shownTheme.accent || Theme.accent)
                readonly property bool isLight: bg.hslLightness > 0.6
                // (Going past a theme with a picture to one without, the Image can
                // still say it is ready: what counts is that this one has one.)
                readonly property bool hasShot: !!page.shownTheme.preview && shotImg.status === Image.Ready

                Rounded {
                    anchors.fill: parent
                    radius: Math.max(10, Theme.radius)

                    Rectangle {
                        anchors.fill: parent
                        gradient: Gradient {
                            GradientStop { position: 0; color: shotFrame.bg }
                            GradientStop { position: 1; color: shotFrame.isLight ? Qt.darker(shotFrame.bg, 1.12) : Qt.darker(shotFrame.bg, 1.55) }
                        }
                    }
                    // No picture of itself (a theme of the player's own): a
                    // small Home drawn from its values. A bar of tabs, then
                    // covers, the first one chosen.
                    Item {
                        id: sketch
                        // (Opacity: shown again by `visible`, a thing in a Rounded
                        // stays hidden.)
                        opacity: shotFrame.hasShot ? 0 : 1
                        anchors.fill: parent
                        readonly property var look: page.shownTheme
                        readonly property real corner: look.radius !== undefined ? Math.min(12, look.radius) : 8
                        readonly property int edgeWidth: look.rimWidth !== undefined ? look.rimWidth : 1
                        readonly property color edge: look.rim || (shotFrame.isLight ? "#40000000" : "#40ffffff")
                        readonly property color ink: look.text || (shotFrame.isLight ? "#141414" : "#ffffff")
                        readonly property real cardW: Math.floor((width - 48 - 3 * 24) / 4)
                        Row {
                            x: 24; y: 24; spacing: 8
                            Repeater {
                                model: 4
                                Rectangle {
                                    required property int index
                                    width: index === 0 ? 72 : 56; height: 24
                                    radius: Math.min(12, sketch.corner)
                                    color: index === 0 ? shotFrame.accent : shotFrame.raised
                                    border.width: index === 0 ? 0 : sketch.edgeWidth
                                    border.color: sketch.edge
                                }
                            }
                        }
                        Row {
                            x: 24; y: 72; spacing: 24
                            Repeater {
                                model: 4
                                Item {
                                    id: cover
                                    required property int index
                                    readonly property bool chosen: index === 0
                                    readonly property real offset: sketch.look.offset || 0
                                    width: sketch.cardW
                                    height: Math.min(width * 1.5, sketch.height - 72 - 88)
                                    Rectangle {   // its hard shadow
                                        opacity: cover.chosen && cover.offset > 0 ? 1 : 0
                                        x: cover.offset; y: cover.offset
                                        width: parent.width; height: parent.height
                                        radius: sketch.corner
                                        color: Qt.darker(shotFrame.accent, 2.2)
                                    }
                                    Rectangle {
                                        anchors.fill: parent
                                        radius: sketch.corner
                                        color: shotFrame.raised
                                        border.width: cover.chosen ? 4 : sketch.edgeWidth
                                        border.color: cover.chosen ? shotFrame.accent : sketch.edge
                                    }
                                }
                            }
                        }
                        Column {   // the chosen game's name, and a line about it
                            anchors { left: parent.left; bottom: parent.bottom; margins: 24 }
                            spacing: 8
                            Rectangle { width: 176; height: 16; radius: Math.min(4, sketch.corner); color: sketch.ink }
                            Rectangle { width: 256; height: 8; radius: Math.min(4, sketch.corner); color: sketch.ink; opacity: 0.5 }
                        }
                    }
                    Image {
                        id: shotImg
                        opacity: shotFrame.hasShot ? 1 : 0
                        anchors.fill: parent
                        source: page.shownTheme.preview || ""
                        fillMode: Image.PreserveAspectCrop
                        sourceSize: Qt.size(960, 600)
                        asynchronous: true
                        cache: true
                    }
                }
                // Crisp outer hairline around the screenshot.
                Rectangle {
                    anchors.fill: parent
                    radius: Math.max(10, Theme.radius)
                    color: "transparent"
                    border.width: 1
                    border.color: shotFrame.isLight ? "#30000000" : "#35ffffff"
                }
                // Active badge in the top-right corner when viewing the theme in use.
                Rectangle {
                    visible: page.shownInUse
                    anchors { top: parent.top; right: parent.right; margins: 16 }
                    width: inUseLabel.implicitWidth + 16 + 24
                    height: 32
                    radius: 16
                    color: Theme.fade(Theme.scrim, 0.72)
                    border.width: 1
                    border.color: Theme.fade(Theme.good, 0.65)
                    Row {
                        anchors.centerIn: parent
                        spacing: 8
                        Rectangle {
                            anchors.verticalCenter: parent.verticalCenter
                            width: 8; height: 8; radius: 4
                            color: Theme.good
                        }
                        Text {
                            id: inUseLabel
                            anchors.verticalCenter: parent.verticalCenter
                            text: qsTr("In use")
                            color: "white"
                            font.family: Theme.font
                            font.pixelSize: Math.round(Theme.textSmall * 0.85)
                            font.weight: Font.DemiBold
                        }
                    }
                }
            }

            // Contextual body: Theme details
            Column {
                visible: page.selectedKind === "theme"
                width: previewCol.width
                spacing: 12

                Text {
                    width: parent.width
                    text: page.shownTheme.name || ""
                    color: Theme.text
                    font.family: Theme.displayFont
                    font.pixelSize: Theme.textLarge
                    font.weight: Font.DemiBold
                    elide: Text.ElideRight
                }
                Text {
                    visible: !!(page.shownTheme.author && page.shownTheme.author !== "Mudos")
                    width: parent.width
                    text: page.shownTheme.author ? qsTr("By %1").arg(page.shownTheme.author) : ""
                    color: Theme.textDim
                    font.family: Theme.font
                    font.pixelSize: Theme.textSmall
                }
                Text {
                    visible: !!(page.shownTheme.description)
                    width: parent.width
                    text: page.shownTheme.description || ""
                    color: Theme.textDim
                    font.family: Theme.font
                    font.pixelSize: Theme.textBody
                    wrapMode: Text.WordWrap
                    lineHeight: 1.18
                }
                Row {
                    visible: !!(page.shownTheme.colours && page.shownTheme.colours.length > 1)
                    spacing: 12
                    topPadding: 4
                    Row {
                        anchors.verticalCenter: parent.verticalCenter
                        spacing: 8
                        Repeater {
                            model: (page.shownTheme.colours || []).slice(0, 12)
                            Rectangle {
                                required property string modelData
                                width: 14; height: 14; radius: 7
                                color: modelData
                                border.width: 1
                                border.color: Theme.fade(Theme.text, 0.25)
                            }
                        }
                    }
                    Text {
                        anchors.verticalCenter: parent.verticalCenter
                        text: qsTr("%1 accent colours").arg(Format.number((page.shownTheme.colours || []).length))
                        color: Theme.textDim
                        font.family: Theme.font
                        font.pixelSize: Theme.textSmall
                    }
                }
                Text {
                    visible: page.shownInUse && Themes.problems.length > 0
                    width: parent.width
                    wrapMode: Text.WordWrap
                    maximumLineCount: 3
                    elide: Text.ElideRight
                    text: qsTr("Some of this theme could not be used: %1").arg(Themes.problems.join("; "))
                    color: Theme.warn
                    font.family: Theme.font
                    font.pixelSize: Theme.textSmall
                }
            }

            // Contextual body: Redesigned clean accent colour selector
            Column {
                visible: page.selectedKind === "colour" && Theme.flavours.length > 1
                width: previewCol.width
                spacing: 16

                Item {
                    width: parent.width
                    height: Math.max(colTitle.implicitHeight, colMeta.implicitHeight)
                    Text {
                        id: colTitle
                        anchors { left: parent.left; verticalCenter: parent.verticalCenter }
                        text: qsTr("Accent colour")
                        color: Theme.text
                        font.family: Theme.displayFont
                        font.pixelSize: Theme.textLarge
                        font.weight: Font.DemiBold
                    }
                    Row {
                        id: colMeta
                        anchors { right: parent.right; verticalCenter: parent.verticalCenter }
                        spacing: 10
                        Text {
                            text: Theme.currentFlavour.name || ""
                            color: Theme.accentText
                            font.family: Theme.font
                            font.pixelSize: Theme.textBody
                            font.weight: Font.DemiBold
                        }
                        Text {
                            anchors.verticalCenter: parent.verticalCenter
                            text: qsTr("%1 / %2").arg(Format.number(page.flavourIndex + 1)).arg(Format.number(Theme.flavours.length))
                            color: Theme.textDim
                            font.family: Theme.font
                            font.pixelSize: Theme.textSmall
                        }
                    }
                }

                // Clean matte/satin circular swatch grid (no oversized Gel blobs).
                Flow {
                    width: parent.width
                    spacing: 14
                    Repeater {
                        model: Theme.flavours
                        Item {
                            id: swItem
                            required property var modelData
                            readonly property bool chosen: modelData.id === Theme.currentFlavour.id
                            width: 48; height: 48
                            // Outer selection ring with clean gap.
                            Rectangle {
                                anchors.fill: parent
                                radius: width / 2
                                color: "transparent"
                                border.width: swItem.chosen ? 2.5 : 0
                                border.color: Theme.text
                                opacity: swItem.chosen ? 1 : 0
                                Behavior on opacity { NumberAnimation { duration: Theme.fast } }
                            }
                            Rectangle {
                                id: swatchDisc
                                anchors.centerIn: parent
                                width: swItem.chosen ? 36 : 42
                                height: width
                                radius: width / 2
                                color: swItem.modelData.color
                                border.width: 1
                                border.color: Theme.fade(Theme.text, 0.22)
                                Behavior on width { NumberAnimation { duration: Motion.moveTime; easing.type: Motion.curve } }
                                Text {
                                    anchors.centerIn: parent
                                    visible: swItem.chosen
                                    text: "✓"
                                    color: Theme.on(swatchDisc.color)
                                    font.pixelSize: 20
                                    font.weight: Font.Bold
                                }
                            }
                            TapHandler {
                                onTapped: {
                                    Ui.touchMode = true
                                    Theme.flavour = swItem.modelData.id
                                    Sounds.play("slider")
                                }
                            }
                        }
                    }
                }

                // Subtle live accent gradient strip + navigation hint.
                Column {
                    width: parent.width
                    spacing: 10
                    Rectangle {
                        width: parent.width
                        height: 8
                        radius: 4
                        gradient: Gradient {
                            orientation: Gradient.Horizontal
                            GradientStop { position: 0; color: Theme.accent }
                            GradientStop { position: 1; color: Theme.accent2 }
                        }
                    }
                    Text {
                        width: parent.width
                        text: qsTr("Use left and right to preview live across highlights, borders and ambient light.")
                        color: Theme.textDim
                        font.family: Theme.font
                        font.pixelSize: Theme.textSmall
                        wrapMode: Text.WordWrap
                    }
                }
            }

            // Contextual body: Motion / Sounds / Sound level
            Column {
                visible: page.selectedKind === "motion" || page.selectedKind === "sounds" || page.selectedKind === "soundLevel"
                width: previewCol.width
                spacing: 12

                Text {
                    width: parent.width
                    text: page.selectedKind === "motion" ? qsTr("Motion")
                        : page.selectedKind === "sounds" ? qsTr("Sounds")
                        : qsTr("Sound level")
                    color: Theme.text
                    font.family: Theme.displayFont
                    font.pixelSize: Theme.textLarge
                    font.weight: Font.DemiBold
                }
                Text {
                    width: parent.width
                    text: page.selectedKind === "motion"
                        ? qsTr("Full motion uses animated transitions, flowing highlights and ambient movement. Reduced keeps changes quick and still.")
                        : page.selectedKind === "sounds"
                        ? qsTr("Short interface cues when moving, selecting, backing out or hitting the edge of a list.")
                        : qsTr("Sets the loudness of Mudos interface sounds without changing game volume.")
                    color: Theme.textDim
                    font.family: Theme.font
                    font.pixelSize: Theme.textBody
                    wrapMode: Text.WordWrap
                    lineHeight: 1.18
                }
            }
        }
    }
}
