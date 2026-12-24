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
        requested: "You asked to start in recovery.",
        held: "You held View and Menu while the console started.",
        unfinished: "The console didn't finish starting last time.",
        update: "The console didn't start after an update, so this time it started with the standard kernel.",
        crashed: "The console's screen stopped working and couldn't start again.",
        cores: "The console didn't finish starting with all 8 processor cores, so this time it started with 6."
    })
    property string reason: Boot.reason

    // The menus, as a stack: main › Start an earlier version › Are you sure?
    property var pages: [mainPage()]
    readonly property var page: pages[pages.length - 1]
    function open(p) { pages = pages.concat([p]); list.currentIndex = 0 }
    function back() { if (pages.length > 1) { pages = pages.slice(0, -1); list.currentIndex = 0 } }

    function mainPage() {
        const cores = menu.reason !== "cores" ? [] : [
            { text: "Reset to stock performance", detail: "6 processor cores, and the standard graphics cores and speeds",
              action: () => { Boot.coresStock(); menu.say("Back to stock. The spare cores stay off.") } },
            { text: "Try 8 cores again", detail: "From the next full start. If it fails again, this screen comes back.",
              action: () => { Boot.coresRetry(); menu.say("The spare cores will be tried at the next start.") } },
        ]
        // Started from a snapshot: keep it for good, or go back (the main
        // system is what the loader starts by default).
        const snap = Boot.bootedSnapshot < 0 ? [] : [
            { text: qsTr("Restore this snapshot permanently"),
              detail: qsTr("Snapshot #%1 becomes the main system, then the console restarts").arg(Format.number(Boot.bootedSnapshot)),
              action: () => menu.open({ title: qsTr("Restore Snapshot #%1 permanently?").arg(Format.number(Boot.bootedSnapshot)),
                                        note: qsTr("It replaces the system the console normally starts. Your games, saves and settings are not touched."),
                                        items: [
                  { text: qsTr("Yes, restore and restart"),
                    action: () => { Boot.restoreSnapshot(Boot.bootedSnapshot); menu.say(qsTr("Restoring. The console restarts by itself.")) } },
                  { text: qsTr("No"), action: () => menu.back() },
              ] }) },
            { text: qsTr("Return to main system"), detail: qsTr("Restart into the system the console normally starts"),
              action: () => menu.open(confirmPage(qsTr("Restart into the main system?"), () => Boot.restart())) },
        ]
        return { title: "Recovery", items: cores.concat(snap).concat([
            { text: Boot.standalone ? "Start the console" : "Continue to the console",
              detail: "Carry on as normal", action: () => menu.continued() },
            { text: "Start an earlier version", detail: "Another kernel, or the system as it was before a change. Only for the next start.",
              action: () => menu.open(versionsPage()) },
            { text: "Reset the look", detail: "Go back to the standard theme, in case a theme is what went wrong",
              action: () => { Boot.resetAppearance(); menu.say("The look is back to the standard theme.") } },
            { text: "Restart the console", detail: "Start the console and its services afresh",
              action: () => Boot.restartConsole() },
            { text: "Reset Mudos", detail: "Settings and preferences back to the start, and setup again. Games, saves and sign-ins stay.",
              action: () => menu.open(twicePage(menu.resetQuestion, menu.resetNote, "Reset and restart",
                                                () => { Boot.resetMudos(); menu.say("Resetting. The console restarts by itself.") })) },
            { text: "Factory restore", detail: Boot.hasInstaller ? "Restart into the installer" : "Erase everything of yours and start as a new console",
              action: () => Boot.hasInstaller
                  ? menu.open(confirmPage("Restart into the on-disk installer?", () => Boot.factoryRestore()))
                  : menu.open(twicePage(menu.factoryQuestion, menu.factoryNote, "Erase everything and restart",
                                                () => { Boot.factoryRestore(); menu.say("Erasing. The console restarts by itself.") })) },
            { text: "Show the boot menu on the next start", detail: "Needs a keyboard: press any key while the screen is still black",
              action: () => menu.open(confirmPage("Restart and show the boot menu?", () => Boot.showBootMenuNextTime())) },
            { text: "Open a text console", detail: "Needs a keyboard. Sign in as your own user.",
              action: () => Boot.textConsole() },
            { text: "Restart", action: () => Boot.restart() },
            { text: "Turn off", action: () => Boot.powerOff() },
        ]) }
    }
    function versionsPage() {
        const items = Boot.entries().filter(e => !e.current).map(e => ({
            text: e.title, detail: e.detail,
            action: () => menu.open(confirmPage("Restart with " + e.title.charAt(0).toLowerCase() + e.title.slice(1) + "?",
                                                () => Boot.startEntry(e.id)))
        }))
        return { title: "Start an earlier version",
                 note: "Only the next start uses it. The one after goes back to normal.",
                 items: items.length ? items : [{ text: "There is nothing else to start", action: () => menu.back() }] }
    }
    // Asked twice (F23): what it does, then a last chance.
    readonly property string resetQuestion: "Reset Mudos?"
    readonly property string resetNote: "Mudos's settings and preferences go back to how they were at the start (theme, layout, "
        + "frame generation, the overlay, the home screen; on a BC-250 its tuning, back to stock), and setup runs again. "
        + "Your games, saves, sign-ins and downloads stay."
    readonly property string factoryQuestion: "Factory restore?"
    readonly property string factoryNote: "Everything of yours is erased from this console: games, saves kept only here, "
        + "sign-ins, Wi-Fi networks, paired controllers and all settings. Saves in a store's cloud or on your home server are not touched. "
        + "The console then starts as new, at setup."
    function twicePage(question, note, yesText, yes) {
        return { title: question, note: note, items: [
            { text: "Continue", action: () => menu.open({ title: "Are you sure?", note: "This cannot be undone.", items: [
                { text: "No, keep everything", action: () => { menu.back(); menu.back() } },
                { text: yesText, action: yes },
            ] }) },
            { text: "No", action: () => menu.back() },
        ] }
    }
    function confirmPage(question, yes) {
        return { title: question, items: [
            { text: "Yes, restart", action: yes },
            { text: "No", action: () => menu.back() },
        ] }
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
                     Boot.bootedSnapshot >= 0 ? qsTr("The console is running from Snapshot #%1.").arg(Format.number(Boot.bootedSnapshot)) : ""]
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
            text: "This console"
            color: menu.dim
            font.family: menu.font
            font.pixelSize: 24
        }
        Text {
            text: Boot.online && Boot.address ? Boot.address : "Not connected to a network"
            color: menu.ink
            font.family: menu.font
            font.pixelSize: 34
        }
        Text {
            width: parent.width
            visible: Boot.online && !!Boot.address
            text: "Reachable over ssh from a computer on the same network."
            color: menu.dim
            font.family: menu.font
            font.pixelSize: 22
            wrapMode: Text.WordWrap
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
            model: menu.pages.length > 1 ? [["a", "Select"], ["b", "Back"]] : [["a", "Select"]]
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
