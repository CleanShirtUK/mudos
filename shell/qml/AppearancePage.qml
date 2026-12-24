import QtQuick
import QtQuick.Effects
import Mudos

// Theme and colour, across the whole width. Themes are cards drawn in their own
// colours (a little picture of each, not just a name); A puts one on. Colours
// change as you move across them: highlights, outlines and the light behind
// everything follow at once, and the choice is kept for next time.
// A theme is a folder in "Themes" (manage files from your phone); new ones
// appear here as soon as they arrive.
SubPage {
    id: page
    title: "Appearance"
    hints: themes.activeFocus
           ? [{ button: "a", text: themes.focusedId === Themes.current ? "In use" : "Use theme" }, { button: "b", text: "Done" }]
           : [{ button: "b", text: "Done" }]

    readonly property int cardW: 256
    readonly property int cardH: 160

    component Heading: Column {
        width: parent ? parent.width : 0
        property alias text: head.text
        property alias note: sub.text
        spacing: 4
        Text {
            id: head
            color: Theme.text
            font.family: Theme.displayFont
            font.pixelSize: Theme.textLarge
            font.weight: Font.DemiBold
        }
        Text {
            id: sub
            width: parent.width
            wrapMode: Text.WordWrap
            visible: text.length > 0
            color: Theme.textDim
            font.family: Theme.font
            font.pixelSize: Theme.textSmall
        }
    }

    Backing { target: choices; padding: 28 }
    Column {
        id: choices
        width: parent.width
        spacing: 22

        Heading {
            text: "Theme"
            note: "How the whole console is laid out and drawn. Press A to put one on."
        }

        ListView {
            id: themes
            focus: true
            width: parent.width
            height: page.cardH + 64
            orientation: ListView.Horizontal
            spacing: 28
            clip: false
            interactive: false
            keyNavigationEnabled: true
            highlightMoveDuration: Theme.fast
            highlightRangeMode: ListView.ApplyRange
            preferredHighlightBegin: 0
            preferredHighlightEnd: width - page.cardW
            model: Themes.available
            readonly property var focused: Themes.available[currentIndex] || ({})
            readonly property string focusedId: focused.id || ""
            Component.onCompleted: currentIndex = Math.max(0, Themes.available.findIndex(t => t.id === Themes.current))
            KeyNavigation.down: swatches.visible ? swatches : feel
            Keys.onPressed: (event) => {
                Sounds.step(themes, event, "across")
                if (Buttons.is(event, Buttons.a) && themes.focusedId) {
                    Themes.current = themes.focusedId
                    event.accepted = true
                }
            }

            delegate: Item {
                id: card
                required property var modelData
                required property int index
                readonly property bool current: ListView.isCurrentItem && themes.activeFocus
                readonly property bool inUse: modelData.id === Themes.current
                readonly property color bg: modelData.background || "#101418"
                readonly property color raised: modelData.surface || Qt.lighter(bg, 1.6)
                readonly property color accent: inUse ? Theme.accent : (modelData.accent || Theme.accent)
                readonly property bool light: bg.hslLightness > 0.6
                readonly property bool hasShot: shot.status === Image.Ready
                width: page.cardW
                height: themes.height
                scale: current ? 1.04 : 1
                Behavior on scale { NumberAnimation { duration: Theme.fast; easing.type: Easing.OutCubic } }

                // The picture: the theme's own background, its colour glowing
                // in a corner, a tab bar and three tiles.
                Rectangle {
                    id: pic
                    width: page.cardW
                    height: page.cardH
                    radius: 18
                    clip: true
                    gradient: Gradient {
                        GradientStop { position: 0; color: card.bg }
                        GradientStop { position: 1; color: card.light ? Qt.darker(card.bg, 1.12) : Qt.darker(card.bg, 1.6) }
                    }
                    // The theme's real screenshot, rounded like the card; the
                    // drawn picture below stays for themes without one.
                    Image {
                        id: shot
                        anchors.fill: parent
                        source: card.modelData.preview || ""
                        fillMode: Image.PreserveAspectCrop
                        sourceSize: Qt.size(page.cardW * 2, page.cardH * 2)
                        asynchronous: true
                        visible: false
                    }
                    Rectangle { id: shotMask; anchors.fill: parent; radius: pic.radius; visible: false; layer.enabled: true }
                    MultiEffect {
                        anchors.fill: parent
                        source: shot
                        visible: card.hasShot
                        maskEnabled: true
                        maskSource: shotMask
                        z: 1
                    }
                    Repeater {
                        model: card.hasShot ? 0 : 4
                        Rectangle {
                            required property int index
                            width: 150 + index * 50
                            height: width
                            radius: width / 2
                            x: pic.width - width / 2 - 10
                            y: pic.height - width / 2 + 10
                            color: card.accent
                            opacity: 0.22 - index * 0.045
                        }
                    }
                    Row {
                        visible: !card.hasShot
                        x: 14; y: 14
                        spacing: 6
                        Repeater {
                            model: 4
                            Rectangle {
                                required property int index
                                width: index === 0 ? 34 : 26
                                height: 10
                                radius: 5
                                color: index === 0 ? card.accent : (card.light ? "#30000000" : "#40ffffff")
                            }
                        }
                    }
                    Row {
                        visible: !card.hasShot
                        x: 14; y: 44
                        spacing: 10
                        Repeater {
                            model: 3
                            Rectangle {
                                required property int index
                                width: 52; height: 70
                                radius: 8
                                color: card.raised
                                border.width: index === 0 ? 3 : 0
                                border.color: card.accent
                            }
                        }
                    }
                    Row {
                        z: 2
                        x: 14
                        anchors.bottom: parent.bottom
                        anchors.bottomMargin: 14
                        spacing: 6
                        Repeater {
                            model: (card.modelData.colours || []).slice(0, 12)
                            Rectangle {
                                required property var modelData
                                width: 12; height: 12; radius: 6
                                color: modelData
                                border.width: 1
                                border.color: card.light ? "#30000000" : "#40ffffff"
                            }
                        }
                    }
                    // In use: a tick in the corner.
                    Rectangle {
                        z: 2
                        visible: card.inUse
                        anchors { top: parent.top; right: parent.right; margins: 10 }
                        width: 34; height: 34; radius: 17
                        color: Theme.good
                        Text {
                            anchors.centerIn: parent
                            text: "✓"
                            color: "white"
                            font.pixelSize: 20
                            font.weight: Font.Bold
                        }
                    }
                    border.width: 1
                    border.color: card.light ? "#30000000" : "#30ffffff"
                }
                FocusRing {
                    anchors.fill: pic
                    radius: pic.radius
                    visible: card.current
                }
                Text {
                    anchors { top: pic.bottom; topMargin: 14; left: pic.left; right: pic.right }
                    text: card.modelData.name + (card.inUse ? qsTr(", in use") : "")
                    fontSizeMode: Text.HorizontalFit
                    minimumPixelSize: Math.round(Theme.textSmall * 0.8)
                    elide: Text.ElideRight
                    horizontalAlignment: Text.AlignHCenter
                    color: card.current ? Theme.text : Theme.textDim
                    font.family: Theme.font
                    font.pixelSize: Theme.textBody
                    font.weight: card.current || card.inUse ? Font.DemiBold : Font.Normal
                }
                TapHandler {
                    onTapped: {
                        Ui.touchMode = true
                        themes.currentIndex = card.index
                        themes.forceActiveFocus()
                        Themes.current = card.modelData.id
                    }
                }
            }
        }

        // What the focused theme is, in full (no cut-off lines).
        Text {
            width: Math.min(parent.width, 1500)
            height: Theme.textBody * 2 + 16
            wrapMode: Text.WordWrap
            maximumLineCount: 2
            fontSizeMode: Text.HorizontalFit
            minimumPixelSize: Math.round(Theme.textSmall * 0.8)
            elide: Text.ElideRight
            text: {
                const t = themes.focused
                if (!t.id) return ""
                return [t.author ? "By " + t.author + "." : "", t.description || ""].filter(x => x).join(" ")
            }
            color: Theme.textDim
            font.family: Theme.font
            font.pixelSize: Theme.textBody
        }
        Text {
            visible: Themes.problems.length > 0
            width: Math.min(parent.width, 1500)
            wrapMode: Text.WordWrap
            text: "Some of this theme could not be used, so the default stands in: " + Themes.problems.join("; ")
            color: Theme.warn
            font.family: Theme.font
            font.pixelSize: Theme.textSmall
        }

        // Colour at the left, motion and sound beside it: all of it on one screen.
        Row {
            width: parent.width
            spacing: 48
            Column {
                id: colourCol
                width: swatches.visible ? Math.min(parent.width * 0.58, Theme.flavours.length * 170) : 0
                visible: swatches.visible
                spacing: 22
                Heading {
                    visible: swatches.visible
                    text: "Colour"
                    note: "Tints highlights, outlines and the light behind everything. It changes as you move; B keeps it."
                }

                ListView {
                    id: swatches
                    visible: Theme.flavours.length > 1
                    readonly property int itemW: Math.min(220, Math.floor(parent.width / Math.max(1, Theme.flavours.length)))
                    readonly property int drop: Math.min(132, itemW - 28)
                    width: parent.width
                    height: drop + 70
                    orientation: ListView.Horizontal
                    spacing: 0
                    interactive: false
                    keyNavigationEnabled: true
                    model: Theme.flavours
                    // Match by id: each read of Theme.flavours is a fresh copy, so
                    // indexOf never finds the current one (the highlight snapped back
                    // to the first colour while the colour itself had changed).
                    readonly property int chosen: Math.max(0, Theme.flavours.findIndex(f => f.id === Theme.currentFlavour.id))
                    currentIndex: chosen
                    onActiveFocusChanged: if (activeFocus) currentIndex = chosen
                    onCurrentIndexChanged: {
                        const f = Theme.flavours[currentIndex]
                        if (activeFocus && f && f.id !== Theme.currentFlavour.id) Theme.flavour = f.id
                    }
                    KeyNavigation.up: themes
                    KeyNavigation.down: feel
                    Keys.onPressed: (event) => Sounds.step(swatches, event, "across")

                    delegate: Item {
                        id: sw
                        required property var modelData
                        required property int index
                        readonly property bool current: ListView.isCurrentItem && swatches.activeFocus
                        readonly property bool chosen: index === swatches.chosen
                        width: swatches.itemW
                        height: swatches.height
                        Gel {
                            id: drop
                            anchors { horizontalCenter: parent.horizontalCenter; top: parent.top; topMargin: 8 }
                            width: swatches.drop; height: swatches.drop
                            tint: sw.modelData.color
                            material: "gel"      // a colour swatch, whatever the theme's material
                            chamfer: false
                            FocusRing { anchors.fill: parent; radius: drop.radius; tint: sw.modelData.color; visible: sw.current }
                        }
                        Text {
                            anchors { horizontalCenter: parent.horizontalCenter; top: drop.bottom; topMargin: 16 }
                            text: (sw.chosen ? "✓ " : "") + sw.modelData.name
                            color: sw.current || sw.chosen ? Theme.text : Theme.textDim
                            font.family: Theme.font
                            font.pixelSize: Theme.textBody
                            font.weight: sw.current || sw.chosen ? Font.DemiBold : Font.Normal
                        }
                        TapHandler {
                            onTapped: {
                                Ui.touchMode = true
                                swatches.forceActiveFocus()
                                swatches.currentIndex = sw.index
                            }
                        }
                    }
                }
            }
            Column {
                width: parent.width - (colourCol.visible ? colourCol.width + parent.spacing : 0)
                spacing: 22
                Heading {
                    text: qsTr("Motion and sound")
                    note: qsTr("How much moves, and the small sounds as you go.")
                }
                MenuList {
                    id: feel
                    width: Math.min(parent.width, 900)
                    height: rowHeight * items.length + spacing * (items.length - 1) + topMargin + bottomMargin
                    backed: false
                    KeyNavigation.up: swatches.visible ? swatches : themes
                    readonly property var levels: [0.25, 0.4, 0.6, 0.8, 1.0]
                    items: [
                        { text: qsTr("Motion"), detail: Motion.reduced ? qsTr("Reduced") : qsTr("Full"),
                          action: () => { Motion.reduced = !Motion.reduced } },
                        { text: qsTr("Sounds"), detail: Sounds.enabled ? qsTr("On") : qsTr("Off"),
                          action: () => { Sounds.enabled = !Sounds.enabled } },
                        { text: qsTr("Sound level"), enabled: Sounds.enabled,
                          detail: Format.number(Math.round(Sounds.level * 100)) + "%",
                          action: () => {
                              const i = feel.levels.findIndex(l => l >= Sounds.level - 0.001)
                              Sounds.level = feel.levels[(i + 1) % feel.levels.length]
                          } },
                    ]
                }
            }
        }
    }
}
