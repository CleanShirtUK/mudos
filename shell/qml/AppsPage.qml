import QtQuick
import Mudos

// Apps section: launches the built-in web browser, YouTube, Twitch, Plex,
// Jellyfin, Spotify, Internet Archive, and custom web apps.
SubPage {
    id: page
    objectName: "appsPage"
    title: qsTr("Apps")
    property var apps: []
    property bool widevine: false
    property var androidStatus: ({})
    GameFilter {
        id: androidFilter
        provider: "android"
        installedOnly: true
    }

    hints: [{ button: "a", text: qsTr("Open") }, { button: "x", text: qsTr("Set address") }, { button: "b", text: qsTr("Back") }]

    function load() {
        Backend.call("web.media", {}, (r, err) => {
            if (page.answered(err) && r) {
                page.apps = r.apps || []
                page.widevine = !!r.widevine
            }
        })
        Backend.call("android.status", {}, (r, err) => {
            if (!err && r) page.androidStatus = r
        })
    }

    function toggleAndroid() {
        const next = !(page.androidStatus && page.androidStatus.enabled)
        Busy.run("android-toggle", next ? qsTr("Turning on…") : qsTr("Turning off…"), "android.setEnabled", { enabled: next }, r => {
            if (r) page.androidStatus = r
        })
    }

    function openApp(app) {
        if (!app.url) {
            setAppUrl(app)
            return
        }
        shell.push(Qt.resolvedUrl("BrowserPage.qml"), { shell: shell, query: app.url })
    }

    function setAppUrl(app) {
        shell.askText(qsTr("%1 server address").arg(app.title), app.url || "http://", url => {
            if (!url) return
            Backend.call("web.setMedia", { appId: app.id, url: url, title: app.title, enabled: true }, (r, err) => {
                if (err) { shell.toast(String(err), "bad"); return }
                page.apps = r.apps || []
                page.widevine = !!r.widevine
                shell.toast(qsTr("Saved %1").arg(app.title), "good")
            })
        })
    }

    function addCustom() {
        shell.askText(qsTr("Web app address"), "https://", url => {
            if (!url) return
            const id = "custom-" + Date.now()
            Backend.call("web.setMedia", { appId: id, url: url, title: Web.site(url) || url, enabled: true }, (r, err) => {
                if (err) { shell.toast(String(err), "bad"); return }
                page.apps = r.apps || []
                page.widevine = !!r.widevine
                shell.toast(qsTr("Added web app"), "good")
            })
        })
    }

    function handleKey(button) {
        const cur = menu.selected
        if (button === "x" && cur && cur.mediaApp) {
            setAppUrl(cur.mediaApp)
            return true
        }
        return false
    }

    Component.onCompleted: load()

    aside: {
        const cur = menu.selected
        if (cur && cur.key === "browser")
            return ({ title: qsTr("Web browser"), about: qsTr("Browse the web, read game guides, and manage bookmarks with shared store sign-ins.") })
        const app = cur && cur.mediaApp
        if (!app) return ({ title: qsTr("Apps"), about: qsTr("Open the web browser, media services, and web apps.") })
        const note = app.drm && !page.widevine
            ? qsTr("This service needs Widevine DRM, which is not installed on this console.")
            : !app.url ? qsTr("Set your server address before opening.") : qsTr("Opens in the built-in browser.")
        return ({ title: app.title, about: app.url || "", note: note })
    }

    MenuList {
        id: menu
        focus: true
        width: page.listWidth
        height: page.area.height
        items: {
            const rows = [
                {
                    key: "browser",
                    text: qsTr("Web browser"),
                    icon: "globe",
                    action: () => shell.push(Qt.resolvedUrl("BrowserPage.qml"), { shell: shell }),
                },
            ]
            for (let i = 0; i < page.apps.length; i++) {
                const app = page.apps[i]
                rows.push({
                    key: "media:" + app.id,
                    text: app.title,
                    icon: app.icon || "globe",
                    value: !app.url ? qsTr("Set address") : (app.drm && !page.widevine ? qsTr("Needs Widevine") : ""),
                    mediaApp: app,
                    action: () => page.openApp(app),
                })
            }
            rows.push({
                key: "add",
                text: qsTr("Add web app…"),
                icon: "plus",
                action: () => page.addCustom(),
            })
            androidFilter.revision; Backend.games.revision
            for (let k = 0; k < androidFilter.count; k++) {
                const ag = androidFilter.get(k)
                rows.push({
                    key: "android:" + ag.id,
                    text: ag.title,
                    icon: "phone",
                    value: qsTr("Android"),
                    action: () => shell.launch(ag.id),
                })
            }
            if (page.androidStatus && (page.androidStatus.waydroidInstalled || page.androidStatus.enabled)) {
                rows.push({
                    key: "android-toggle",
                    text: qsTr("Android apps (Waydroid)"),
                    icon: "phone",
                    value: page.androidStatus.enabled ? (page.androidStatus.ready ? qsTr("Ready") : qsTr("Needs setup")) : qsTr("Off"),
                    busy: Busy.text("android-toggle"),
                    action: () => page.toggleAndroid(),
                    panel: {
                        title: qsTr("Android apps (Waydroid)"),
                        about: page.androidStatus.reason || qsTr("Installed Waydroid apps appear here and in your library."),
                        options: Ui.onOff(!!page.androidStatus.enabled).options,
                        current: !!page.androidStatus.enabled,
                        toggle: true,
                        pick: () => page.toggleAndroid(),
                    },
                })
            }
            return rows
        }
    }
}
