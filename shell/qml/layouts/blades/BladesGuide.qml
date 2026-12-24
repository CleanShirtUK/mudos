import QtQuick
import Mudos

// In a game: one blade of brushed metal swings in from the left over the
// dimmed picture, as on the original's guide: a darker band across its top
// with the title and the time, dark lettering straight on the metal with a
// soft white glow on the chosen line, a darker band at its foot with the
// buttons, and its curved edge on the right carrying the game's name and a
// ring of light. The bumpers turn to the power blade, stood beside it.
FocusScope {
    id: root
    readonly property bool hasHints: true   // its own, in the blade's foot (GuideMenu adds none)
    property var shell
    property var game: ({})
    property var frameGen: null
    property int current: 0
    readonly property real sheetW: Math.round(width * 0.415)
    readonly property real strip: 64
    readonly property real bulge: 22
    // How far in the curved edge is at y (0 at the middle, `bulge` at the
    // ends), so what sits beside it follows it (OBS-03): the bands' ends,
    // each line and its glow, the buttons at the foot.
    function curveInset(y) {
        const t = (y - height / 2) / (height / 2)
        return bulge * t * t
    }
    // The row to stand on after the blades are built again: any change to
    // them (frame generation's status arriving just after the guide opens,
    // A on a line whose text changes) makes the Repeater build new lists and
    // drops the one that had focus, which left the guide deaf to the pad.
    property int keepRow: 0
    onBladesChanged: Qt.callLater(restoreList)
    function restoreList() {
        const l = lists.itemAt(current)
        if (!l) return
        l.currentIndex = Math.max(0, Math.min(keepRow, l.count - 1))
        if (root.activeFocus) l.forceActiveFocus()
    }
    onActiveFocusChanged: if (activeFocus) {
        current = 0
        keepRow = 0
        lists.itemAt(0) && lists.itemAt(0).reset()
        Qt.callLater(focusList)
        Backend.call("framegen.status", {}, (r, err) => { root.frameGen = !err && r.running ? r : null })
    }
    function focusList() { const l = lists.itemAt(current); if (l) l.forceActiveFocus() }
    function turn(i) {
        if (i < 0 || i >= blades.length || i === current) return
        current = i
        reveal.restart()
        focusList()
    }
    function nextMultiplier() {
        if (!root.shell.frameGenActive(frameGen)) { root.shell.restartWithFrameGen(frameGen); return }
        const list = frameGen.multipliers, now = frameGen.running.settings.multiplier
        Backend.call("framegen.set", { multiplier: list[(list.indexOf(now) + 1) % list.length] }, (r, err) => {
            if (err) root.shell.toast(err, "bad"); else root.frameGen = r
        })
    }
    function power(method) { Backend.call(method, {}, (r, error) => { if (error) shell.toast(error, "bad") }) }

    readonly property var blades: [
        { name: root.game.title || "Game", title: root.game.title || "Game", items: [
            { text: "Resume", action: () => root.shell.resumeGame() },
            root.shell && root.shell.emulatorRows.length ? { text: "Game settings", action: () => root.shell.openEmulatorSettings() } : null,
            { text: "Quick settings", subtitle: "Wi-Fi, Bluetooth, Audio & toggles",
              action: () => root.shell.openQuickSettings() },
            { text: "Performance overlay: " + (root.shell ? root.shell.perfLevelName() : "Off"),
              subtitle: "A cycles detail views live", action: () => root.shell.cyclePerfOverlay() },
            { text: "Friends" + (root.shell && root.shell.social.unread ? " (" + root.shell.social.unread + " new)" : ""), action: () => root.shell.openSocial() },
            root.shell && root.shell.achievementsLine() ? { text: "Achievements", subtitle: root.shell.achievementsLine(), action: () => root.shell.openAchievements() } : null,
            root.frameGen ? { text: root.shell.frameGenText(root.frameGen),
                              subtitle: root.shell.frameGenHint(root.frameGen), action: () => root.nextMultiplier() } : null,
            { text: "Controls", action: () => root.shell.openGameControls() },
            { text: "Quit game", danger: true, action: () => root.shell.quitGame() },
        ].filter(x => x) },
        { name: "Power", title: "Power", items: [
            root.shell && root.shell.canSuspend ? { text: "Sleep", action: () => root.power("system.sleep") } : null,
            { text: "Restart", action: () => root.power("system.restart") },
            { text: "Turn off", action: () => root.power("system.powerOff") },
        ].filter(x => x) },
    ]

    Keys.onPressed: (event) => {
        if (Buttons.is(event, Buttons.b)) { shell.resumeGame(); event.accepted = true }
        else if (event.key === Buttons.lb) { turn(current - 1); event.accepted = true }
        else if (event.key === Buttons.rb) { turn(current + 1); event.accepted = true }
    }

    Rectangle { anchors.fill: parent; color: Qt.rgba(0.04, 0.03, 0.01, 0.72) }   // the picture, dimmed

    // The other blade, stood beside this one: its edge only.
    BladeEdge {
        z: 1
        rightSide: false
        inner: root.sheetW + root.strip
        reach: root.strip + 60
        height: root.height
        strip: root.strip
        bulge: root.bulge
        labelSize: 30
        grooveTop: root.height * 0.30
        tint: "#b9c0c5"
        label: root.blades[(root.current + 1) % root.blades.length].name
    }

    // The blade: brushed metal, its curved edge on the right.
    BladeMetal {
        z: 2
        width: root.sheetW - root.strip * 0.5
        height: root.height
    }
    BladeEdge {
        id: edge
        z: 3
        rightSide: false
        inner: root.sheetW
        reach: root.strip + 60
        height: root.height
        strip: root.strip
        bulge: root.bulge
        labelSize: 30
        grooveTop: root.height * 0.30
        tint: "#d9dee1"
        clipInner: true   // the metal sheet meets its strip along the curve (OBS-03)
        label: root.blades[root.current].name
    }
    Rectangle {   // a ring of light near the top of the edge
        z: 4
        x: root.sheetW - root.strip * 0.5 - width / 2 - 6
        y: root.height * 0.17
        width: 34; height: 34; radius: 17
        color: "transparent"
        border.width: 5
        border.color: Qt.lighter(Theme.accent, 1.3)
        Rectangle {
            anchors.centerIn: parent
            width: parent.width + 10; height: width; radius: width / 2
            color: "transparent"
            border.width: 3
            border.color: Theme.fade(Theme.accent, 0.35)
        }
    }

    Item {   // the bands and what is on the metal: under the edge's strip, so
             // the bands' ends tuck beneath it and all meet along its curve
        id: face
        z: 2.5
        width: root.sheetW - root.strip * 0.5 - 10
        height: root.height
        BladeBand { width: parent.width; height: 132; bulge: root.bulge; bladeHeight: root.height
                    lineInset: root.strip * 0.5 - 10 }
        Text {
            x: 92; y: 0; height: 132
            verticalAlignment: Text.AlignVCenter
            width: parent.width - 330
            fontSizeMode: Text.Fit
            minimumPixelSize: Theme.textSmall
            wrapMode: Text.WordWrap
            maximumLineCount: 2
            elide: Text.ElideRight
            text: root.blades[root.current].title
            color: "white"
            font.family: Theme.displayFont
            font.pixelSize: 40
            style: Text.Raised; styleColor: Qt.rgba(0, 0, 0, 0.35)
        }
        NetworkIcon {
            anchors { right: guideClock.left; rightMargin: 18; verticalCenter: guideClock.verticalCenter }
            ink: "white"; alert: "#ffd27a"
        }
        BladesClock {
            id: guideClock
            anchors { right: parent.right; rightMargin: 50 + root.bulge }   // clear of the curve up here
            y: 66 - height / 2
            color: "white"
            font.weight: Font.Normal
            style: Text.Raised; styleColor: Qt.rgba(0, 0, 0, 0.35)
        }

        Item {   // the band at the foot
            anchors.bottom: parent.bottom
            width: parent.width; height: 190
            clip: true
            id: foot
            BladeBand { anchors.fill: parent; footer: true; bulge: root.bulge; bladeHeight: root.height
                        bladeY: root.height - foot.height; lineInset: root.strip * 0.5 - 10 }
            // The buttons step in with the edge, each beside the curve at its height.
            Repeater {
                model: [{ button: "b", text: qsTr("Back to game") }, { button: "a", text: qsTr("Select") },
                        { button: "guide", text: qsTr("Hold: Power") }]
                ButtonHint {
                    required property var modelData
                    required property int index
                    x: foot.width - 46 - width - root.curveInset(root.height - foot.height + y + height / 2)
                    y: 24 + index * 50
                    layoutDirection: Qt.RightToLeft
                    button: modelData.button
                    text: modelData.text
                }
            }
            Column {
                anchors { left: parent.left; leftMargin: 92; top: parent.top; topMargin: 24 }
                spacing: 12
                ButtonHint { button: "lb"; text: "Guide" }
                ButtonHint { button: "rb"; text: "Power" }
            }
        }

        Repeater {
            id: lists
            model: root.blades
            ListView {   // dark lettering on the metal, lines between
                id: list
                required property var modelData
                required property int index
                function reset() { currentIndex = 0 }
                visible: index === root.current
                opacity: visible ? reveal.value : 0
                x: 72; y: 152
                width: face.width - 120
                height: face.height - y - 200
                // Every line fits between the bands, never scrolled or cut
                // (FB-01: an emulated game with achievements and frame
                // generation has nine, and "Quit game" fell under the foot).
                readonly property real natural: modelData.items.reduce((sum, it) => sum + (it.subtitle ? 96 : 70), 0)
                readonly property real fit: natural > height ? height / natural : 1
                clip: true
                model: modelData.items
                interactive: false
                keyNavigationEnabled: true
                highlightMoveDuration: 90
                highlight: Rectangle {   // the chosen line: a soft glow of white, ending at the curve
                    width: list.width - root.curveInset(list.y + y - list.contentY + height / 2)
                    radius: 6
                    gradient: Gradient {
                        orientation: Gradient.Horizontal
                        GradientStop { position: 0.0; color: Qt.rgba(1, 1, 1, 0.95) }
                        GradientStop { position: 0.55; color: Qt.rgba(1, 1, 1, 0.55) }
                        GradientStop { position: 1.0; color: Qt.rgba(1, 1, 1, 0.08) }
                    }
                }
                delegate: Item {
                    id: row
                    required property var modelData
                    required property int index
                    // How far in the edge is beside this line: its rule stops
                    // there and its words sit along the same curve.
                    readonly property real inset: root.curveInset(list.y + y - list.contentY + height / 2)
                    width: list.width - inset
                    height: Math.floor((modelData.subtitle ? 96 : 70) * list.fit)
                    Column {
                        anchors { left: parent.left; leftMargin: 20 + root.bulge - row.inset; right: parent.right; verticalCenter: parent.verticalCenter }
                        Text {
                            text: row.modelData.text
                            color: row.modelData.danger ? "#9a1c14" : "#16191b"
                            font.family: Theme.font
                            font.pixelSize: 31
                            style: Text.Raised; styleColor: Qt.rgba(1, 1, 1, 0.45)
                        }
                        Text {
                            visible: !!row.modelData.subtitle
                            text: row.modelData.subtitle || ""
                            color: "#4a5156"
                            font.family: Theme.font
                            font.pixelSize: 23
                        }
                    }
                    Rectangle { visible: row.index < list.count - 1; anchors.bottom: parent.bottom; width: parent.width; height: 1; color: Qt.rgba(0, 0, 0, 0.22) }
                    Rectangle { visible: row.index < list.count - 1; anchors.bottom: parent.bottom; anchors.bottomMargin: -1; width: parent.width; height: 1; color: Qt.rgba(1, 1, 1, 0.55) }
                }
                Keys.onPressed: (event) => {
                    if (Buttons.is(event, Buttons.a)) {
                        root.keepRow = currentIndex
                        const it = modelData.items[currentIndex]
                        if (it && it.action) it.action()
                        event.accepted = true
                    }
                }
            }
        }
    }
    QtObject { id: reveal; property real value: 1
        function restart() { anim.restart() } }
    NumberAnimation { id: anim; target: reveal; property: "value"; from: 0; to: 1; duration: 90 }
}
