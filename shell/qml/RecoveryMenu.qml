import QtQuick
import Mudos

// Recovery: what to do when the console did not start properly, or the
// player asked (holding View + Menu at the splash, or System › Restart to
// recovery). The controller drives it like any menu. It does not use the
// theme: a broken theme must not break the way out of it. Authored at
// 1920x1080; the owner scales it to the screen.
FocusScope {
    id: menu
    width: 1920
    height: 1080
    // "Continue": in the session, back to the console; on its own, start it.
    signal continued()

    readonly property color ground: "#0b0d12"
    readonly property color ink: "#eceff4"
    readonly property color dim: "#8a93a3"
    readonly property color mint: "#96e8cd"
    readonly property string font: "Noto Sans"

    readonly property var reasons: ({
        erase: qsTr("Erasing this console didn't finish. Choose to erase everything again. If this screen comes back, install Mudos again from a USB stick."),
        requested: qsTr("You asked to start in recovery."),
        held: qsTr("You held View and Menu while the console started."),
        unfinished: qsTr("The console didn't finish starting last time."),
        update: qsTr("The console didn't start after an update, so it started an older way this time."),
        crashed: qsTr("The console's screen stopped working and couldn't start again."),
        cores: qsTr("The console didn't start with all 8 processor cores, so this time it started with 6.")
    })
    property string reason: Boot.reason

    // The menus, as a stack: main › Start an earlier version › Are you sure?
    property var pages: [mainPage()]
    readonly property var page: pages[pages.length - 1]
    function open(p) { pages = pages.concat([p]); list.currentIndex = 0 }
    function back() { if (pages.length > 1) { pages = pages.slice(0, -1); list.currentIndex = 0 } }

    function mainPage() {
        const cores = menu.reason !== "cores" ? [] : [
            { text: qsTr("Undo the BC-250 tuning"), detail: qsTr("Standard cores and speeds"),
              action: () => { Boot.coresStock(); menu.say(qsTr("Turn the console off and on again to finish.")) } },
            { text: qsTr("Try 8 cores again"), detail: qsTr("At the next start. If it fails again, this screen comes back."),
              action: () => { Boot.coresRetry(); menu.say(qsTr("All 8 cores are tried at the next start.")) } },
        ]
        // Started from a snapshot: keep it for good, or go back (the main
        // system is what the loader starts by default). If the snapshot was
        // already restored and only the boot menu update failed, offer repair
        // only so the full restore is never rerun.
        const snap = Boot.bootedSnapshot < 0 ? [] : (Boot.bootRepairNeeded ? ((Boot.bootRepairState === "restore-in-progress" || Boot.bootRepairState === "invalid") ? [
            { text: Boot.bootRepairState === "invalid" ? qsTr("Restore status unavailable") : qsTr("Keeping this version…"),
              detail: Boot.bootRepairState === "invalid"
                      ? qsTr("A restore may have started; do not restore it again")
                      : qsTr("A restore is already in progress; do not restore it again"),
              action: () => menu.say(Boot.bootRepairState === "invalid"
                                     ? qsTr("A restore may have started; do not restore it again.")
                                     : qsTr("A restore is already in progress; do not restore it again.")) },
        ] : [
            { text: qsTr("Update boot menu and restart"),
              detail: Boot.bootRepairState === "reboot-pending"
                      ? qsTr("The earlier version is restored and the boot menu is updated; restart to finish")
                      : qsTr("The earlier version is already restored; do not restore it again"),
              action: () => {
                  if (Boot.repairBootConfig())
                      menu.say(qsTr("Working. The console restarts by itself."))
                  else
                      menu.say(qsTr("Restore status unavailable. Do not restore it again."))
              } },
        ]) : [
            { text: qsTr("Keep this version"),
              detail: qsTr("The console restarts, and uses this version from then on"),
              action: () => menu.open({ title: qsTr("Keep earlier version %1?").arg(Format.number(Boot.bootedSnapshot)),
                                        note: qsTr("It replaces the system the console normally starts. Your games, saves and settings are not touched."),
                                        items: [
                  { text: qsTr("No"), action: () => menu.back() },
                  { text: qsTr("Yes, keep it and restart"),
                    action: () => { Boot.restoreSnapshot(Boot.bootedSnapshot); menu.say(qsTr("Working. The console restarts by itself.")) } },
              ] }) },
            { text: qsTr("Go back to the latest version"), detail: qsTr("Restarts the console"),
              action: () => menu.open(confirmPage(qsTr("Go back to the latest version?"), () => Boot.restart())) },
        ])
        const erase = { text: qsTr("Erase everything"), detail: qsTr("Makes the console like new"),
                        action: () => menu.open(twicePage(menu.factoryQuestion, menu.factoryNote, qsTr("Erase everything and restart"),
                                                () => { Boot.factoryRestore(); menu.say(qsTr("Erasing. The console restarts by itself.")) })) }
        // Half erased: not a console to go on with, in this version or an earlier one.
        const start = menu.reason === "erase" ? [erase] : [
            { text: Boot.standalone ? qsTr("Start the console") : qsTr("Continue to the console"), action: () => menu.continued() },
            { text: qsTr("Start an earlier version"), detail: qsTr("How the console was before an update. You can go back afterwards."),
              action: () => menu.open(versionsPage()) },
        ]
        return { title: qsTr("Recovery"), items: cores.concat(snap).concat(start).concat([
            { text: qsTr("Use the standard theme"), detail: qsTr("If the screen looks wrong since you changed the theme"),
              action: () => { Boot.resetAppearance(); menu.say(qsTr("The console now uses the standard theme.")) } },
            { text: qsTr("Restart Mudos only"), detail: qsTr("Takes a few seconds"),
              action: () => Boot.restartConsole() },
            { text: qsTr("Reset settings"), detail: qsTr("Keeps your games, saves and sign-ins"),
              action: () => menu.open(twicePage(menu.resetQuestion, menu.resetNote, qsTr("Reset and restart"),
                                                () => { Boot.resetMudos(); menu.say(qsTr("Resetting. The console restarts by itself.")) })) },
            !Boot.hasInstaller ? (menu.reason === "erase" ? null : erase) :
            { text: qsTr("Reinstall Mudos"), detail: qsTr("Restarts into the installer"),
              action: () => menu.open(confirmPage(qsTr("Restart into the installer?"), () => Boot.reinstall(),
                                                  qsTr("Nothing is erased until you confirm the reinstall there."))) },
            { text: qsTr("Restart and show the start menu"), detail: qsTr("For experts. Needs a keyboard: press any key while the screen is black."),
              action: () => menu.open(confirmPage(qsTr("Restart and show the start menu?"), () => Boot.showBootMenuNextTime())) },
            { text: qsTr("Open a text console"), detail: qsTr("For experts. Needs a keyboard."),
              action: () => Boot.textConsole() },
            { text: qsTr("Restart"), action: () => Boot.restart() },
            { text: qsTr("Turn off"), action: () => Boot.powerOff() },
        ]).filter(i => i) }
    }
    function versionsPage() {
        const items = Boot.entries().filter(e => !e.current).map(e => ({
            text: e.title, detail: e.detail,
            action: () => menu.open(confirmPage(qsTr("Restart with this version?"),
                                                () => Boot.startEntry(e.id), e.title))
        }))
        return { title: qsTr("Start an earlier version"),
                 note: qsTr("Only the next start uses it. The one after goes back to normal."),
                 items: items.length ? items : [{ text: qsTr("There is no earlier version"), action: () => menu.back() }] }
    }
    // Asked twice (F23): what it does, then a last chance.
    readonly property string resetQuestion: qsTr("Reset settings?")
    readonly property string resetNote: qsTr("Everything you chose in Mudos goes back to how it was, with a BC-250's cores, speeds and fan, and setup runs again. Your games, saves, sign-ins and downloads stay.")
    readonly property string factoryQuestion: qsTr("Erase everything?")
    readonly property string factoryNote: qsTr("Your games, sign-ins, Wi-Fi networks, paired controllers, settings, the earlier versions of the system, and the saves kept only on this console are erased. Saves kept online by a store or on a computer at home are not touched.")
    function twicePage(question, note, yesText, yes) {
        return { title: question, note: note, items: [
            { text: qsTr("No"), action: () => menu.back() },
            { text: qsTr("Continue"), action: () => menu.open({ title: qsTr("Are you sure?"), note: qsTr("This cannot be undone."), items: [
                { text: qsTr("No, keep everything"), action: () => { menu.back(); menu.back() } },
                { text: yesText, action: yes },
            ] }) },
        ] }
    }
    function confirmPage(question, yes, note = "") {
        return { title: question, note: note, items: [
            { text: qsTr("No"), action: () => menu.back() },
            { text: qsTr("Yes, restart"), action: yes },
        ] }
    }
    ResetFailure {
        onHappened: (title, text) => {
            menu.message = ""
            menu.pages = [menu.mainPage()]
            menu.open({ title: title, note: text, items: [{ text: qsTr("Back"), action: () => menu.back() }] })
        }
        onBootRepairNeeded: (title, text) => {
            menu.message = ""
            menu.pages = [menu.mainPage()]
            menu.open({ title: title, note: text, items: [
                { text: qsTr("Retry boot menu update"),
                  action: () => {
                  if (Boot.repairBootConfig())
                      menu.say(qsTr("Working. The console restarts by itself."))
                  else
                      menu.say(qsTr("Restore status unavailable. Do not restore it again."))
              } },
                { text: qsTr("Back"), action: () => menu.back() },
            ] })
        }
    }
    property string message: ""
    function say(text) { message = text; messageTimer.restart() }
    Timer { id: messageTimer; interval: 4000; onTriggered: menu.message = "" }

    Keys.onPressed: (event) => {
        if (Buttons.is(event, Buttons.b) && pages.length > 1) { back(); event.accepted = true }
    }

    Rectangle { anchors.fill: parent; color: menu.ground }

    Image {
        id: logo
        source: "qrc:/qt/qml/Mudos/assets/boot-logo.png"
        height: 84
        width: sourceSize.width * height / sourceSize.height
        x: 160
        y: 110
        smooth: true
        mipmap: true
    }
    Column {
        id: head
        x: 160
        y: 250
        width: 1100
        spacing: 18
        Text {
            text: menu.page.title
            color: menu.ink
            font.family: menu.font
            font.pixelSize: 54
            font.weight: Font.Light
        }
        Text {
            width: parent.width
            visible: text !== ""
            text: menu.pages.length > 1 ? (menu.page.note || "")
                  : [menu.reasons[menu.reason] || "",
                     Boot.bootedSnapshot >= 0 ? qsTr("Earlier version %1 is running.").arg(Format.number(Boot.bootedSnapshot)) : ""]
                        .filter(t => !!t).join(" ")
            color: menu.dim
            font.family: menu.font
            font.pixelSize: 28
            wrapMode: Text.WordWrap
        }
    }

    ListView {
        id: list
        x: 160
        y: head.y + head.height + 50
        width: 1100
        height: 1080 - y - 150
        focus: true
        model: menu.page.items
        spacing: 6
        keyNavigationEnabled: true
        highlightMoveDuration: 120
        Keys.onPressed: (event) => {
            if (Buttons.is(event, Buttons.a)) {
                const item = menu.page.items[currentIndex]
                if (item && item.action) item.action()
                event.accepted = true
            }
        }
        MoreBelow { view: list; banded: false; color: menu.ink; font.family: menu.font; font.pixelSize: 28 }
        delegate: Rectangle {
            // Never clipped (docs/themes/README.md): shown while all of it is in view.
            opacity: Ui.fits(y, height, list.contentY, list.height) ? 1 : 0
            Behavior on opacity { NumberAnimation { duration: Theme.fast } }
            id: row
            required property var modelData
            required property int index
            readonly property bool current: ListView.isCurrentItem
            width: list.width
            height: modelData.detail ? 104 : 76
            radius: 14
            color: current ? Qt.rgba(0.59, 0.91, 0.80, 0.14) : "transparent"
            border.color: current ? menu.mint : "transparent"
            border.width: 2
            Column {
                anchors { left: parent.left; leftMargin: 32; right: parent.right; rightMargin: 32; verticalCenter: parent.verticalCenter }
                spacing: 4
                Text {
                    text: row.modelData.text
                    color: menu.ink
                    font.family: menu.font
                    font.pixelSize: 32
                    font.weight: row.current ? Font.Medium : Font.Normal
                }
                Text {
                    width: parent.width
                    visible: !!row.modelData.detail
                    text: row.modelData.detail || ""
                    color: menu.dim
                    font.family: menu.font
                    font.pixelSize: 22
                    elide: Text.ElideRight
                }
            }
        }
    }

    // Where this console is on the network: reachable over ssh to fix it from a computer.
    Column {
        x: 1340
        y: 300
        width: 420
        spacing: 10
        Text {
            text: qsTr("This console")
            color: menu.dim
            font.family: menu.font
            font.pixelSize: 24
        }
        Text {
            text: Boot.online && Boot.address ? Boot.address : qsTr("Not connected to a network")
            color: menu.ink
            font.family: menu.font
            font.pixelSize: 34
        }
    }

    Text {   // what an action did
        x: 160
        y: 960
        text: menu.message
        color: menu.mint
        font.family: menu.font
        font.pixelSize: 26
    }
    Row {   // the buttons, drawn plainly
        anchors { right: parent.right; rightMargin: 160; bottom: parent.bottom; bottomMargin: 80 }
        spacing: 40
        Repeater {
            model: menu.pages.length > 1 ? [["a", qsTr("Select")], ["b", qsTr("Back")]] : [["a", qsTr("Select")]]
            Row {
                required property var modelData
                spacing: 14
                Rectangle {
                    width: 44; height: 44; radius: 22
                    color: Buttons.color(modelData[0])
                    Text {
                        anchors.centerIn: parent
                        text: Buttons.label(modelData[0])
                        color: "#101318"
                        font.family: menu.font
                        font.pixelSize: 22
                        font.bold: true
                    }
                }
                Text {
                    anchors.verticalCenter: parent.verticalCenter
                    text: modelData[1]
                    color: menu.ink
                    font.family: menu.font
                    font.pixelSize: 28
                }
            }
        }
    }
}
