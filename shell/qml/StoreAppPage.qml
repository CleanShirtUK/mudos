import QtQuick
import Mudos

// Storefront detail page for non-game Flatpak (Flathub) and Android APK apps.
SubPage {
    id: page
    zone: "store"
    property var game: ({})
    readonly property string appKind: game.appKind || "flatpak"
    readonly property bool isApk: appKind === "apk"
    readonly property string appId: game.id || game.packageName || ""
    readonly property string packageName: game.packageName || game.id || ""
    readonly property string downloadUrl: game.downloadUrl || ""
    readonly property string appIcon: game.icon || (game.art || {}).icon || ""
    property bool installed: !!game.installed
    property bool busy: false
    property string statusText: ""
    property var androidStatus: ({})
    readonly property bool waydroidReady: !isApk || !!androidStatus.ready
        || (!!androidStatus.waydroidInstalled && !!androidStatus.initialized && androidStatus.binderAvailable !== false)
    title: game.title || qsTr("App")
    detail: isApk ? qsTr("Android APK") : qsTr("Flathub")
    hints: confirm.visible ? []
         : [{ button: "a", text: page.busy ? qsTr("Working…") : page.installed ? qsTr("Open") : qsTr("Install") },
            { button: "b", text: qsTr("Back") }]

    readonly property var actionItems: {
        const rows = []
        if (page.installed) {
            rows.push({
                key: "open",
                text: qsTr("Open"),
                icon: "play",
                detail: page.busy ? qsTr("Opening…") : "",
                action: () => page.launchApp()
            })
            if (!page.isApk) {
                rows.push({
                    key: "uninstall",
                    text: qsTr("Uninstall"),
                    icon: "trash",
                    detail: "",
                    action: () => confirm.ask(
                        qsTr("Uninstall %1?").arg(page.title),
                        qsTr("Removes this Flatpak app from your console."),
                        qsTr("Uninstall"),
                        () => page.uninstallApp()
                    )
                })
            }
        } else {
            rows.push({
                key: "install",
                text: qsTr("Install"),
                icon: "download",
                detail: page.isApk && !page.waydroidReady ? qsTr("Waydroid setup needed")
                      : (page.busy ? qsTr("Installing…") : (page.isApk ? qsTr("Android APK") : qsTr("Flathub"))),
                action: () => page.installApp()
            })
        }
        return rows
    }

    Component.onCompleted: {
        if (page.isApk) {
            Backend.call("android.status", {}, (r, err) => {
                if (!err && r) page.androidStatus = r
            })
        }
    }

    Connections {
        target: Backend
        function onNotification(method, params) {
            if (method !== "apps.changed") return
            if (page.isApk) {
                Backend.call("android.apps", {}, (r, err) => {
                    if (!err && r) {
                        page.androidStatus = r.status || page.androidStatus
                        page.installed = (r.apps || []).some(a => (a.packageName || a.key) === page.packageName)
                    }
                })
            } else {
                Backend.call("web.apps", {}, (r, err) => {
                    if (!err && r) {
                        page.installed = (r.flatpakApps || []).some(a => a.appId === page.appId && !!a.installed)
                    }
                })
            }
        }
    }

    function installApp() {
        if (page.busy) return
        if (page.isApk && !page.waydroidReady) {
            page.shell.toast(page.androidStatus.setupHint || qsTr("Set up Waydroid before installing Android apps."), "bad")
            return
        }
        page.busy = true
        page.statusText = qsTr("Installing %1…").arg(page.title)
        if (page.isApk) {
            Backend.call("store.installApk", {
                url: page.downloadUrl,
                title: page.title,
                packageName: page.packageName
            }, (r, err) => {
                page.busy = false
                page.statusText = ""
                if (err) {
                    page.shell.toast(err, "bad")
                    return
                }
                if (r && r.queued) {
                    page.shell.toast(qsTr("Downloading %1 in Downloads…").arg(page.title), "info")
                    return
                }
                page.installed = true
                page.shell.toast(qsTr("Installed %1").arg(page.title), "good")
            })
        } else {
            Backend.call("web.installFlatpak", { appId: page.appId }, (r, err) => {
                page.busy = false
                page.statusText = ""
                if (err) {
                    page.shell.toast(err, "bad")
                    return
                }
                if (r && r.queued) {
                    page.shell.toast(qsTr("Downloading %1 in Downloads…").arg(page.title), "info")
                    return
                }
                page.installed = true
                page.shell.toast(qsTr("Installed %1").arg(page.title), "good")
            })
        }
    }

    function launchApp() {
        if (page.busy) return
        page.busy = true
        page.statusText = qsTr("Opening %1…").arg(page.title)
        const method = page.isApk ? "android.launch" : "web.launchFlatpak"
        const params = page.isApk ? { package: page.packageName } : { appId: page.appId }
        Backend.call(method, params, (r, err) => {
            page.busy = false
            page.statusText = ""
            if (err) {
                page.shell.toast(err, "bad")
                return
            }
            page.shell.toast(qsTr("Opened %1").arg(page.title), "good")
        })
    }

    function uninstallApp() {
        if (page.busy || page.isApk) return
        page.busy = true
        page.statusText = qsTr("Removing %1…").arg(page.title)
        Backend.call("web.uninstallFlatpak", { appId: page.appId }, (r, err) => {
            page.busy = false
            page.statusText = ""
            if (err) {
                page.shell.toast(err, "bad")
                return
            }
            page.installed = false
            page.shell.toast(qsTr("Removed %1").arg(page.title), "good")
        })
    }

    aside: ({
        title: page.isApk ? qsTr("Android APK") : qsTr("Flathub"),
        about: page.game.summary || "",
        facts: [
            { label: qsTr("Source"), value: page.isApk ? qsTr("Android APK") : qsTr("Flathub") },
            page.game.category ? { label: qsTr("Category"), value: page.game.category } : null,
            { label: qsTr("Package"), value: page.packageName },
            { label: qsTr("Status"), value: page.installed ? qsTr("Installed") : qsTr("Not installed") },
        ].filter(x => !!x)
    })

    Column {
        id: headerCol
        width: page.listWidth
        spacing: 24

        Row {
            width: parent.width
            spacing: 24
            Rectangle {
                id: iconBox
                width: 112
                height: 112
                radius: Theme.radius
                color: Theme.surface
                border.width: Theme.edge
                border.color: Theme.rule

                Text {
                    anchors.centerIn: parent
                    visible: appImg.status !== Image.Ready
                    text: (page.title || "?").charAt(0).toUpperCase()
                    textFormat: Text.PlainText
                    color: Theme.accentText
                    font.family: Theme.headingFont
                    font.pixelSize: Math.round(Theme.textLarge * 1.4)
                    font.weight: Font.Bold
                }
                Image {
                    id: appImg
                    anchors { fill: parent; margins: 12 }
                    source: !page.appIcon ? "" : /^https?:/.test(page.appIcon) ? "image://art/" + encodeURIComponent(page.appIcon) : page.appIcon
                    fillMode: Image.PreserveAspectFit
                    asynchronous: true
                    opacity: status === Image.Ready ? 1 : 0
                    Behavior on opacity { NumberAnimation { duration: Theme.normal } }
                }
            }
            Column {
                width: parent.width - iconBox.width - 24
                anchors.verticalCenter: parent.verticalCenter
                spacing: 10
                Text {
                    width: parent.width
                    text: page.title
                    textFormat: Text.PlainText
                    color: Theme.text
                    font.family: Theme.headingFont
                    font.pixelSize: Theme.textLarge
                    font.weight: Theme.headingWeight
                    wrapMode: Text.WordWrap
                    maximumLineCount: 2
                    elide: Text.ElideRight
                }
                Row {
                    spacing: 10
                    Rectangle {
                        height: 32
                        width: sourceLbl.implicitWidth + 24
                        radius: Theme.pill(32)
                        color: Theme.accent
                        Text {
                            id: sourceLbl
                            anchors.centerIn: parent
                            text: page.isApk ? qsTr("Android APK") : qsTr("Flathub")
                            textFormat: Text.PlainText
                            color: Theme.on(Theme.accent)
                            font.family: Theme.font
                            font.pixelSize: Theme.textSmall - 2
                            font.weight: Font.Bold
                        }
                    }
                    Rectangle {
                        visible: !!page.game.category
                        height: 32
                        width: catLbl.implicitWidth + 24
                        radius: Theme.pill(32)
                        color: Theme.surface
                        border.width: Theme.edge
                        border.color: Theme.rule
                        Text {
                            id: catLbl
                            anchors.centerIn: parent
                            text: page.game.category || ""
                            textFormat: Text.PlainText
                            color: Theme.textDim
                            font.family: Theme.font
                            font.pixelSize: Theme.textSmall - 2
                            font.weight: Font.DemiBold
                        }
                    }
                    Rectangle {
                        visible: page.installed
                        height: 32
                        width: instLbl.implicitWidth + 24
                        radius: Theme.pill(32)
                        color: Theme.good
                        Text {
                            id: instLbl
                            anchors.centerIn: parent
                            text: qsTr("Installed")
                            textFormat: Text.PlainText
                            color: Theme.on(Theme.good)
                            font.family: Theme.font
                            font.pixelSize: Theme.textSmall - 2
                            font.weight: Font.Bold
                        }
                    }
                }
            }
        }

        Text {
            width: parent.width
            visible: text !== ""
            text: page.game.summary || ""
            textFormat: Text.PlainText
            color: Theme.textDim
            font.family: Theme.font
            font.pixelSize: Theme.textBody
            wrapMode: Text.WordWrap
        }

        Rectangle {
            visible: page.isApk && !page.waydroidReady
            width: parent.width
            height: warnCol.implicitHeight + 28
            radius: Theme.radius
            color: Theme.surface
            border.width: Math.max(2, Theme.edge)
            border.color: Theme.warn
            Column {
                id: warnCol
                anchors { left: parent.left; right: parent.right; verticalCenter: parent.verticalCenter; margins: 18 }
                spacing: 6
                Text {
                    width: parent.width
                    text: qsTr("Waydroid is not ready")
                    textFormat: Text.PlainText
                    color: Theme.warn
                    font.family: Theme.headingFont
                    font.pixelSize: Theme.textSmall
                    font.weight: Font.Bold
                }
                Text {
                    width: parent.width
                    text: page.androidStatus.setupHint || page.androidStatus.reason || qsTr("Enable and initialize Waydroid in Apps before installing Android APKs.")
                    textFormat: Text.PlainText
                    color: Theme.textDim
                    font.family: Theme.font
                    font.pixelSize: Theme.textSmall
                    wrapMode: Text.WordWrap
                }
            }
        }

        Notice {
            visible: page.statusText !== ""
            width: parent.width
            busy: true
            text: page.statusText
        }

        MenuList {
            id: menu
            focus: true
            width: parent.width
            height: Math.max(Theme.row, page.actionItems.length * Theme.row + 16)
            items: page.actionItems
        }
    }

    ConfirmDialog {
        id: confirm
        parent: page
        anchors.fill: parent
        returnFocus: menu
    }
}
