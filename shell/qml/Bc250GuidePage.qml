import QtQuick
import Mudos

// BC-250 Hardware › Guided tuning (also offered once in first-start setup,
// skipped with one press). What it does, then Start: the daemon runs it all
// (bc250.guideStart) and the test screen (Bc250TestScreen) shows it, results
// included. Its first part, the spare processor cores, turns them on at a
// start: the console restarts once, and the guide carries on from there by
// itself. Every part keeps only what passed; if the console hangs during a
// test it starts on the last good settings (bc250-trial-check, and for the
// processor cores mudos-coreunlock.efi's recovery).
SubPage {
    id: page
    title: qsTr("Guided tuning")
    property var hw: ({ tools: {}, test: {}, cu: {}, cpu: {}, gpu: {}, sensors: {}, cores: {} })
    property bool fromSetup: false
    busyScreen: fromSetup
    pane: fromSetup ? null : ({ title: qsTr("Settings"), rows: Panes.settings, at: "bc250" })
    Bc250Guide { id: guide; shell: page.shell; hw: page.hw; fromSetup: page.fromSetup; onHandedOver: page.shell.pop(page) }

    hints: [{ button: "a", text: qsTr("Select") }, { button: "b", text: qsTr("Back") }]

    loading: !loaded   // P8: dots until the daemon first answers
    onRetry: () => refresh()
    function refresh() { Backend.call("bc250.status", {}, (r, e) => { if (page.answered(e || (r ? "" : qsTr("no answer")))) page.hw = r }) }
    Component.onCompleted: refresh()

    aside: menu.selected ? menu.selected.panel : null

    MenuList {
        id: menu
        width: page.listWidth
        focus: true
        items: guide.canTune
            ? [{ text: guide.startText, busy: guide.starting ? qsTr("Starting…") : "", action: () => guide.start(),
                 panel: { title: guide.startText,
                          about: qsTr("Tests extra cores and faster speeds, and keeps what passes. The fan gets loud, and you can't play meanwhile."),
                          facts: [{ label: qsTr("Takes"), value: qsTr("About %1 minutes").arg(Format.number(guide.minutes)) },
                                  { label: qsTr("To stop it"), value: qsTr("Press %1").arg(Buttons.label("b")) }],
                          note: guide.needsRestart ? qsTr("The console restarts once first, then carries on by itself.") : "" } },
               { text: page.fromSetup ? qsTr("Skip for now") : qsTr("Not now"), action: () => page.shell.pop(page),
                 panel: { title: page.fromSetup ? qsTr("Skip for now") : qsTr("Not now"),
                          about: qsTr("You can do this later in Settings, BC-250 hardware.") } }]
            : [{ text: page.fromSetup ? qsTr("Continue") : qsTr("Back"), action: () => page.shell.pop(page),
                 panel: { title: qsTr("Not available yet"), about: qsTr("This console does not have the tuning tools yet. An update brings them.") } }]
    }
}
