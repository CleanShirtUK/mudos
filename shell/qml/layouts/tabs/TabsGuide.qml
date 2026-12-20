import QtQuick
import Mudos

// The in-game menu, drawn by gamescope over the (frozen) game.
FocusScope {
    readonly property bool hasHints: true   // its own HintBar (GuideMenu adds none)
    id: root
    property var shell
    property var game: ({})

    // Frame generation the game started with, changed live from here.
    property var frameGen: null
    onActiveFocusChanged: if (activeFocus) {
        menu.currentIndex = 0
        Backend.call("framegen.status", {}, (r, err) => {
            root.frameGen = !err && r.running ? r : null
        })
    }
    function nextMultiplier() {
        if (!root.shell.frameGenActive(frameGen)) { root.shell.restartWithFrameGen(frameGen); return }
        const list = frameGen.multipliers, now = frameGen.running.settings.multiplier
        const next = list[(list.indexOf(now) + 1) % list.length]
        Backend.call("framegen.set", { multiplier: next }, (r, err) => {
            if (err) root.shell.toast(err, "bad")
            else root.frameGen = r
        })
    }

    Keys.onPressed: (event) => {
        if (Buttons.is(event, Buttons.b)) { shell.resumeGame(); event.accepted = true }
    }

    Rectangle {   // scrim fades the game behind, panel itself is solid for legibility
        anchors.fill: parent
        color: Theme.scrim
    }
    Glass {
        id: panel
        anchors { left: parent.left; top: parent.top; margins: 24 }
        width: 640
        // As tall as its rows and hints: a short menu is a short panel.
        height: Math.min(parent.height - 48, 72 + body.implicitHeight + 56 + guideHints.height + 56)

        Column {
            id: body
            anchors { left: parent.left; right: parent.right; top: parent.top; margins: 56; topMargin: 72 }
            spacing: 28
            StatusRow { id: status; width: parent.width }
            Column {
                id: nowPlaying
                width: parent.width
                spacing: 8
                Text {
                    text: "Now playing"
                    color: Theme.textDim
                    font.family: Theme.font
                    font.pixelSize: Theme.textSmall
                }
                Text {
                    width: parent.width
                    text: root.game.title || ""
                    color: Theme.text
                    font.family: Theme.displayFont
                    font.capitalization: Theme.displayCaps
                    font.letterSpacing: Theme.displaySpacing
                    font.pixelSize: Theme.textTitle
                    font.weight: Font.DemiBold
                    wrapMode: Text.WordWrap
                    maximumLineCount: 2
                    elide: Text.ElideRight
                }
            }
            MenuList {
                id: menu
                width: parent.width
                focus: true
                // Every row fits in the panel, never scrolled or cut (FB-01).
                readonly property real room: root.height - 48 - 72 - status.height - nowPlaying.height
                                             - 2 * body.spacing - 56 - guideHints.height - 56
                rowHeight: Math.max(60, Math.min(84, Math.floor((room - spacing * (items.length - 1)) / Math.max(1, items.length))))
                items: [
                    { text: "Resume", action: () => root.shell.resumeGame() },
                    { text: "Quick settings", subtitle: "Wi-Fi, Bluetooth, Audio & toggles",
                      action: () => root.shell.openQuickSettings() },
                    { text: "Performance overlay: " + (root.shell ? root.shell.perfLevelName() : "Off"),
                      subtitle: "A cycles detail views live", action: () => root.shell.cyclePerfOverlay() },
                    { text: "Friends" + (root.shell && root.shell.social.unread ? " (" + root.shell.social.unread + " new)" : ""), action: () => root.shell.openSocial() },
                    root.shell && root.shell.achievementsLine() ? { text: "Achievements", subtitle: root.shell.achievementsLine(), action: () => root.shell.openAchievements() } : null,
                    root.frameGen
                        ? { text: root.shell.frameGenText(root.frameGen),
                            subtitle: root.shell.frameGenHint(root.frameGen), action: () => root.nextMultiplier() }
                        : null,
                    { text: "Gamepad mode: " + (root.shell ? root.shell.gamepadModeName() : "Gamepad"),
                      subtitle: "A cycles controller profiles",
                      action: () => root.shell.cycleGamepadMode() },
                    { text: "Quit game", danger: true, action: () => root.shell.quitGame() },
                ].filter(x => x)
            }
        }
        HintBar {
            id: guideHints
            anchors { left: parent.left; bottom: parent.bottom; margins: 56 }
            hints: [{ button: "a", text: "Select" }, { button: "b", text: "Back to game" }, { button: "guide", text: "Hold: Power" }]
        }
    }
}
