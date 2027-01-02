import QtQuick
import QtQuick.Controls
import Mudos

// Apps space & standalone page: All apps, Android apps (Waydroid), Utility &
// Flatpak apps, and Web apps (Web browser + media services + custom web apps).
// Works both as a top-level tab inside TabsHome's StackLayout and when pushed
// standalone via shell.push().
FocusScope {
    id: page
    objectName: "appsPage"
    property var shell
    property bool ownHints: true
    property real topInset: 150
    readonly property bool standalone: !!StackView.view
    readonly property bool wholeScreen: standalone
    readonly property bool flat: Theme.panes
    readonly property bool sheetOpen: keyboard.visible || options.visible || confirm.visible

    // Loaded state from daemon RPCs (web.apps + android.apps / android.status).
    property bool loaded: false
    property bool loading: false
    property var webApps: []
    property bool widevine: false
    property bool flatpakAvailable: true
    property string flatpakReason: ""
    property var flatpakApps: []
    property var androidApps: []
    property var androidStatus: ({})
    property string androidError: ""

    // Fallback filter in case android.apps has not yet returned or daemon only synced library rows.
    GameFilter {
        id: androidFilter
        provider: "android"
        installedOnly: true
    }

    // Active category on the left pane (or top strip on non-panes layouts).
    property string category: "all"
    readonly property var categoryRows: [
        { key: "all", text: qsTr("All apps"), icon: "home" },
        { key: "android", text: qsTr("Android apps"), icon: "phone" },
        { key: "flatpak", text: qsTr("Utility & Flatpak apps"), icon: "tools" },
        { key: "web", text: qsTr("Web apps"), icon: "globe" },
    ]
    readonly property int categoryIndex: Math.max(0, categoryRows.findIndex(r => r.key === category))
    readonly property var activeCategory: categoryRows[categoryIndex] || categoryRows[0]

    // Embedded keyboard prompt state ("media-url", "add-web", "install-apk").
    property string promptMode: ""
    property string promptTitle: ""
    property string promptPlaceholder: ""
    property var promptTarget: null
    property string typed: ""

    function iconFor(name) {
        const map = {
            video: "play",
            music: "volume",
            plus: "sparkle",
            browser: "globe",
            android: "phone",
        }
        return map[name] || name || "globe"
    }

    function openCategory(key) {
        category = key
        appGrid.currentIndex = 0
        appGrid.contentY = appGrid.originY
    }

    function arrive() {
        openCategory("all")
        if (!loaded && !loading) load(false)
        if (flat) pane.toCategories()
        else appGrid.forceActiveFocus()
    }

    function toList() {
        if (flat) pane.toCategories()
        else catBar.forceActiveFocus()
    }

    function leaveBar() {
        if (flat) pane.toCategories()
        else appGrid.forceActiveFocus()
    }

    function load(manual) {
        loading = true
        let pending = 2
        const done = () => {
            pending -= 1
            if (pending <= 0) {
                page.loading = false
                page.loaded = true
                if (manual && page.shell) page.shell.toast(qsTr("Apps refreshed"), "good")
            }
        }
        Backend.call("web.apps", {}, (r, err) => {
            if (!err && r) {
                page.webApps = r.webApps || []
                page.widevine = !!r.widevine
                page.flatpakAvailable = r.flatpakAvailable !== false
                page.flatpakReason = r.flatpakReason || ""
                page.flatpakApps = r.flatpakApps || []
                done()
            } else {
                // Backwards-compatible fallback to web.media if needed.
                Backend.call("web.media", {}, (mr, merr) => {
                    if (!merr && mr) {
                        page.webApps = mr.apps || []
                        page.widevine = !!mr.widevine
                    }
                    done()
                })
            }
        })
        Backend.call("android.apps", {}, (r, err) => {
            if (!err && r) {
                page.androidApps = r.apps || []
                page.androidStatus = r.status || ({})
                page.androidError = r.error || ""
                done()
            } else {
                Backend.call("android.status", {}, (sr, serr) => {
                    if (!serr && sr) page.androidStatus = sr
                    done()
                })
            }
        })
    }

    Component.onCompleted: load(false)
    onVisibleChanged: if (visible && !loaded && !loading) load(false)

    Connections {
        target: Backend
        function onNotification(method, params) {
            if (method === "apps.changed" && page.loaded && !page.loading)
                page.load(false)
        }
    }

    // Combine daemon android.apps with androidFilter fallback (deduped by packageName/id).
    readonly property var mergedAndroidApps: {
        androidFilter.revision
        if (Backend.games) Backend.games.revision
        const seen = {}
        const out = []
        for (let i = 0; i < androidApps.length; i++) {
            const a = androidApps[i]
            const key = a.packageName || a.key || a.id
            if (!key || seen[key]) continue
            seen[key] = true
            out.push(a)
        }
        for (let k = 0; k < androidFilter.count; k++) {
            const g = androidFilter.get(k)
            const pkg = g.key || String(g.id || "").replace(/^android:/, "")
            if (!pkg || seen[pkg]) continue
            seen[pkg] = true
            out.push({
                id: g.id,
                key: pkg,
                packageName: pkg,
                title: g.title,
                installed: true,
                isGame: false,
                category: "App",
            })
        }
        // Non-game Android apps first, then Android games.
        return out.slice().sort((a, b) => {
            const ga = a.isGame ? 1 : 0
            const gb = b.isGame ? 1 : 0
            if (ga !== gb) return ga - gb
            return String(a.title || "").localeCompare(String(b.title || ""))
        })
    }

    readonly property var waydroidSummary: {
        const st = androidStatus || ({})
        const installed = !!st.waydroidInstalled
        const enabled = !!st.enabled
        const ready = !!st.ready
        if (!installed) {
            return {
                badge: qsTr("Waydroid not installed"),
                tone: "warn",
                headline: qsTr("Waydroid is not installed on this console"),
                detail: st.setupHint || st.reason || qsTr("Install Waydroid and run 'sudo waydroid init' to enable Android apps and APK/XAPK installs."),
            }
        }
        if (!enabled) {
            return {
                badge: qsTr("Off — Turn on to list Android apps"),
                tone: "dim",
                headline: qsTr("Android apps are turned off"),
                detail: st.setupHint || st.reason || qsTr("Turn on Android apps to list installed Waydroid apps or install APK/XAPK files."),
            }
        }
        if (!ready) {
            return {
                badge: qsTr("Needs setup"),
                tone: "warn",
                headline: st.reason || qsTr("Waydroid needs setup"),
                detail: st.setupHint || qsTr("Run 'sudo waydroid init' once to finish setting up Waydroid."),
            }
        }
        return {
            badge: qsTr("Ready"),
            tone: "good",
            headline: qsTr("Waydroid is ready"),
            detail: androidError ? androidError : (st.setupHint || qsTr("Launch installed Android apps or install an APK or XAPK file.")),
        }
    }

    function makeBrowserTile() {
        return {
            key: "web:browser",
            kind: "browser",
            title: qsTr("Web browser"),
            subtitle: qsTr("Browse the web, guides, and bookmarks"),
            description: qsTr("Browse the web, read game guides, and manage bookmarks with shared store sign-ins."),
            glyph: "globe",
            artIcon: "",
            sourceLabel: qsTr("Built-in"),
            statusText: qsTr("Open"),
            statusTone: "good",
            canOptions: false,
            actionVerb: qsTr("Open"),
        }
    }

    function makeWebTile(app) {
        const needsUrl = !app.url
        const needsWidevine = !!app.drm && !page.widevine
        return {
            key: "web:" + app.id,
            kind: "web",
            title: app.title,
            subtitle: needsUrl ? qsTr("Server address not set") : (Web.site(app.url) || app.url),
            description: needsWidevine
                ? qsTr("This service needs Widevine DRM, which is not installed on this console.")
                : needsUrl ? qsTr("Set your server address before opening.")
                : qsTr("Opens %1 in the built-in browser.").arg(app.url),
            glyph: app.icon || "globe",
            artIcon: "",
            sourceLabel: qsTr("Web app"),
            statusText: needsUrl ? qsTr("Set address") : (needsWidevine ? qsTr("Needs Widevine") : qsTr("Ready")),
            statusTone: needsWidevine ? "warn" : (needsUrl ? "accent" : "dim"),
            canOptions: true,
            actionVerb: needsUrl ? qsTr("Set address") : qsTr("Open"),
            data: app,
        }
    }

    function makeFlatpakTile(app) {
        const busyText = Busy.text("flatpak:" + app.appId) || Busy.text("flatpak-launch:" + app.appId)
        const installed = !!app.installed
        return {
            key: "flatpak:" + app.appId,
            kind: "flatpak",
            title: app.title,
            subtitle: app.description || app.category || qsTr("Flatpak app"),
            description: app.description || qsTr("Flatpak application (%1).").arg(app.appId),
            glyph: app.glyph || "tools",
            artIcon: app.icon || "",
            sourceLabel: app.category ? qsTr("Flatpak · %1").arg(app.category) : qsTr("Flathub"),
            statusText: busyText || (installed ? qsTr("Installed") : (page.flatpakAvailable ? qsTr("Install") : qsTr("Unavailable"))),
            statusTone: busyText ? "accent" : (installed ? "good" : (page.flatpakAvailable ? "accent" : "warn")),
            canOptions: true,
            actionVerb: installed ? qsTr("Open") : qsTr("Install"),
            data: app,
        }
    }

    function makeAndroidTile(app) {
        const isGame = !!app.isGame
        const busyText = Busy.text("android-launch:" + app.packageName)
        return {
            key: "android:" + (app.packageName || app.key),
            kind: "android",
            title: app.title,
            subtitle: app.packageName || app.key || "",
            description: isGame
                ? qsTr("Installed Android game via Waydroid (%1).").arg(app.packageName || app.key)
                : qsTr("Installed Android app via Waydroid (%1).").arg(app.packageName || app.key),
            glyph: isGame ? "gamepad" : "phone",
            artIcon: "",
            sourceLabel: isGame ? qsTr("Android · Game") : (app.category && app.category !== "App" ? qsTr("Android · %1").arg(app.category) : qsTr("Android")),
            statusText: busyText || qsTr("Installed"),
            statusTone: busyText ? "accent" : "good",
            canOptions: true,
            actionVerb: qsTr("Open"),
            data: app,
        }
    }

    function makeStoreTile() {
        return {
            key: "apps:store",
            kind: "store",
            title: qsTr("Browse Store apps"),
            subtitle: qsTr("Discover Flatpak utility apps and Android APKs in the Store."),
            description: qsTr("Open Store to browse and install more utility, media, and Android apps."),
            glyph: "sparkle",
            artIcon: "",
            sourceLabel: qsTr("Store"),
            statusText: qsTr("Browse"),
            statusTone: "accent",
            canOptions: false,
            actionVerb: qsTr("Browse"),
        }
    }

    readonly property var installedFlatpakApps: {
        const out = []
        for (let i = 0; i < flatpakApps.length; i++)
            if (flatpakApps[i] && flatpakApps[i].installed) out.push(flatpakApps[i])
        return out
    }

    readonly property var configuredWebApps: {
        const out = []
        for (let i = 0; i < webApps.length; i++)
            if (webApps[i] && !!webApps[i].url) out.push(webApps[i])
        return out
    }

    readonly property var currentItems: {
        // Touch Busy.active so status pills stay reactive while installing/toggling.
        Busy.active
        const list = []
        if (category === "all") {
            for (let i = 0; i < mergedAndroidApps.length; i++)
                list.push(makeAndroidTile(mergedAndroidApps[i]))
            for (let j = 0; j < installedFlatpakApps.length; j++)
                list.push(makeFlatpakTile(installedFlatpakApps[j]))
            list.push(makeBrowserTile())
            for (let k = 0; k < configuredWebApps.length; k++)
                list.push(makeWebTile(configuredWebApps[k]))
            if (mergedAndroidApps.length + installedFlatpakApps.length < 3)
                list.push(makeStoreTile())
            return list
        }
        if (category === "android") {
            for (let i = 0; i < mergedAndroidApps.length; i++)
                list.push(makeAndroidTile(mergedAndroidApps[i]))
            const st = androidStatus || ({})
            const installed = !!st.waydroidInstalled
            const enabled = !!st.enabled
            const canInstall = installed && (!!st.ready || !!st.initialized)
            const toggleBusy = Busy.text("android-toggle")
            list.push({
                key: "android:status",
                kind: "android-toggle",
                title: installed ? qsTr("Android apps (Waydroid)") : qsTr("Waydroid setup"),
                subtitle: waydroidSummary.headline,
                description: waydroidSummary.detail,
                glyph: installed ? "phone" : "info",
                artIcon: "",
                sourceLabel: qsTr("Waydroid"),
                statusText: toggleBusy || (installed ? (enabled ? (st.ready ? qsTr("Ready") : qsTr("Needs setup")) : qsTr("Off")) : qsTr("Not installed")),
                statusTone: toggleBusy ? "accent" : (installed ? (st.ready ? "good" : (enabled ? "warn" : "dim")) : "warn"),
                canOptions: true,
                actionVerb: installed ? (enabled ? qsTr("Turn off") : qsTr("Turn on")) : qsTr("Setup info"),
            })
            if (installed) {
                const apkBusy = Busy.text("android-apk")
                list.push({
                    key: "android:apk",
                    kind: "android-apk",
                    title: qsTr("Install local APK / XAPK…"),
                    subtitle: st.ready
                        ? qsTr("Install an Android .apk or .xapk file into Waydroid.")
                        : canInstall
                            ? qsTr("Turns on Android apps automatically when you install an .apk or .xapk file.")
                            : qsTr("Initialize Waydroid first before installing local APK or XAPK files."),
                    description: qsTr("Enter the full path to a local .apk or .xapk file to install it into Waydroid."),
                    glyph: "download",
                    artIcon: "",
                    sourceLabel: qsTr("Waydroid"),
                    statusText: apkBusy || (canInstall ? qsTr("Install") : qsTr("Unavailable")),
                    statusTone: apkBusy ? "accent" : (canInstall ? "accent" : "dim"),
                    canOptions: false,
                    actionVerb: qsTr("Install APK / XAPK"),
                })
            }
            if (mergedAndroidApps.length === 0)
                list.push(makeStoreTile())
            return list
        }
        if (category === "flatpak") {
            for (let j = 0; j < installedFlatpakApps.length; j++)
                list.push(makeFlatpakTile(installedFlatpakApps[j]))
            if (installedFlatpakApps.length < 3)
                list.push(makeStoreTile())
            return list
        }
        // "web" category: Web browser first, then configured web apps, then Add web app…
        list.push(makeBrowserTile())
        for (let w = 0; w < configuredWebApps.length; w++)
            list.push(makeWebTile(configuredWebApps[w]))
        list.push({
            key: "web:add",
            kind: "add-web",
            title: qsTr("Add web app…"),
            subtitle: qsTr("Pin any website or self-hosted service."),
            description: qsTr("Add a custom http:// or https:// web app to launch directly from Apps."),
            glyph: "sparkle",
            artIcon: "",
            sourceLabel: qsTr("Web app"),
            statusText: qsTr("Add"),
            statusTone: "accent",
            canOptions: false,
            actionVerb: qsTr("Add"),
        })
        return list
    }

    readonly property var selectedItem: appGrid.currentIndex >= 0 && appGrid.currentIndex < currentItems.length
        ? currentItems[appGrid.currentIndex] : null

    readonly property var shownBanner: {
        if (category === "android") return waydroidSummary
        if (category === "flatpak" && !flatpakAvailable) {
            return {
                badge: qsTr("Flatpak unavailable"),
                tone: "warn",
                headline: flatpakReason || qsTr("Flatpak is not installed on this console"),
                detail: qsTr("Install Flatpak and add the Flathub remote to install utility and media apps here."),
            }
        }
        return null
    }

    readonly property var hints: {
        if (sheetOpen) return []
        const list = []
        const cur = selectedItem
        if (cur && appGrid.activeFocus) {
            list.push({ button: "a", text: cur.actionVerb || qsTr("Open") })
            if (cur.canOptions) list.push({ button: "x", text: qsTr("Options") })
        }
        list.push({ button: "y", text: page.loading ? qsTr("Refreshing…") : qsTr("Refresh") })
        list.push({ button: "b", text: qsTr("Back") })
        return list
    }

    function countLabel(n) {
        return n === 1 ? qsTr("1 app") : qsTr("%1 apps").arg(Format.number(n))
    }

    // ---- Actions -------------------------------------------------------------
    function activateItem(item) {
        if (!item) return
        if (item.kind === "browser") {
            if (page.shell) page.shell.push(Qt.resolvedUrl("BrowserPage.qml"), { shell: page.shell })
            return
        }
        if (item.kind === "web") {
            openWebApp(item.data)
            return
        }
        if (item.kind === "add-web") {
            startPrompt("add-web", qsTr("Add web app"), qsTr("https://example.org"), "https://", null)
            return
        }
        if (item.kind === "flatpak") {
            if (item.data.installed) launchFlatpak(item.data)
            else installFlatpak(item.data)
            return
        }
        if (item.kind === "android") {
            launchAndroidApp(item.data)
            return
        }
        if (item.kind === "android-toggle") {
            if (androidStatus && androidStatus.waydroidInstalled) toggleAndroid()
            else openItemOptions(item)
            return
        }
        if (item.kind === "store") {
            if (page.shell) page.shell.openArea("store")
            return
        }
        if (item.kind === "android-apk") {
            if (!(androidStatus && androidStatus.waydroidInstalled && (androidStatus.ready || androidStatus.initialized))) {
                if (page.shell) page.shell.toast(waydroidSummary.headline, "warn")
                return
            }
            startPrompt("install-apk", qsTr("Install Android APK / XAPK"), qsTr("/home/mudos/Downloads/app.apk or app.xapk"), "/home/", null)
        }
    }

    function openWebApp(app) {
        if (!app) return
        if (!app.url) {
            startPrompt("media-url", qsTr("%1 server address").arg(app.title), qsTr("http://192.168.1.10:8096"), "http://", app)
            return
        }
        if (page.shell) page.shell.push(Qt.resolvedUrl("BrowserPage.qml"), { shell: page.shell, query: app.url })
    }

    function installFlatpak(app) {
        if (!page.flatpakAvailable) {
            if (page.shell) page.shell.toast(page.flatpakReason || qsTr("Flatpak is not installed"), "warn")
            return
        }
        Busy.run("flatpak:" + app.appId, qsTr("Installing…"), "web.installFlatpak", { appId: app.appId }, r => {
            if (r && r.flatpakApps) page.flatpakApps = r.flatpakApps
            if (page.shell) page.shell.toast(qsTr("Installed %1").arg(app.title), "good")
        }, { limit: 600000 })
    }

    function uninstallFlatpak(app) {
        confirm.ask(
            qsTr("Uninstall %1?").arg(app.title),
            qsTr("This removes %1 from your console. You can install it again from Apps later.").arg(app.title),
            qsTr("Uninstall"),
            () => {
                Busy.run("flatpak:" + app.appId, qsTr("Removing…"), "web.uninstallFlatpak", { appId: app.appId }, r => {
                    if (r && r.flatpakApps) page.flatpakApps = r.flatpakApps
                    if (page.shell) page.shell.toast(qsTr("Removed %1").arg(app.title), "good")
                }, { limit: 120000 })
            }
        )
    }

    function launchFlatpak(app) {
        Busy.run("flatpak-launch:" + app.appId, qsTr("Opening…"), "web.launchFlatpak", { appId: app.appId }, () => {
            if (page.shell) page.shell.toast(qsTr("Opened %1").arg(app.title), "good")
        })
    }

    function launchAndroidApp(app) {
        const pkg = app.packageName || app.key
        Busy.run("android-launch:" + pkg, qsTr("Opening…"), "android.launch", { package: pkg }, () => {
            if (page.shell) page.shell.toast(qsTr("Opened %1").arg(app.title), "good")
        })
    }

    function stopAndroidApp(app) {
        const pkg = app.packageName || app.key
        Busy.run("android-stop:" + pkg, qsTr("Stopping…"), "android.stop", { package: pkg }, () => {
            if (page.shell) page.shell.toast(qsTr("Stopped %1").arg(app.title), "good")
        })
    }

    function toggleAndroid() {
        const next = !(page.androidStatus && page.androidStatus.enabled)
        Busy.run("android-toggle", next ? qsTr("Turning on…") : qsTr("Turning off…"), "android.setEnabled", { enabled: next }, r => {
            if (r) page.androidStatus = r
            Backend.call("android.apps", {}, (ar, err) => {
                if (!err && ar) {
                    page.androidApps = ar.apps || []
                    if (ar.status) page.androidStatus = ar.status
                    page.androidError = ar.error || ""
                }
            })
        })
    }

    function removeWebApp(app) {
        confirm.ask(
            qsTr("Remove %1?").arg(app.title),
            qsTr("This hides %1 from your Apps list.").arg(app.title),
            qsTr("Remove"),
            () => {
                Backend.call("web.setMedia", { appId: app.id, url: app.url || "", title: app.title, enabled: false }, (r, err) => {
                    if (err) { if (page.shell) page.shell.toast(String(err), "bad"); return }
                    page.webApps = (r && r.apps) || []
                    if (page.shell) page.shell.toast(qsTr("Removed %1").arg(app.title), "good")
                })
            }
        )
    }

    function openItemOptions(item) {
        if (!item || !item.canOptions) return
        const rows = []
        options.title = item.title
        options.note = item.description || ""

        if (item.kind === "web") {
            const app = item.data
            rows.push({ label: qsTr("Open"), icon: "play", enabled: !!app.url, subtitle: app.url ? "" : qsTr("Set address first"),
                        action: () => page.openWebApp(app) })
            rows.push({ label: qsTr("Set address"), icon: "globe",
                        action: () => page.startPrompt("media-url", qsTr("%1 server address").arg(app.title), qsTr("https://"), app.url || "http://", app) })
            rows.push({ label: qsTr("Remove from Apps"), icon: "trash", danger: true,
                        action: () => page.removeWebApp(app) })
        } else if (item.kind === "flatpak") {
            const app = item.data
            options.note = (app.description ? app.description + "\n" : "") + qsTr("App ID: %1").arg(app.appId)
            if (app.installed) {
                rows.push({ label: qsTr("Open"), icon: "play", action: () => page.launchFlatpak(app) })
                const systemWide = app.installation === "system"
                rows.push({ label: qsTr("Uninstall"), icon: "trash", danger: true, enabled: !systemWide,
                            subtitle: systemWide ? qsTr("Installed system-wide") : "",
                            action: () => page.uninstallFlatpak(app) })
            } else {
                rows.push({ label: qsTr("Install from Flathub"), icon: "download", enabled: page.flatpakAvailable,
                            subtitle: page.flatpakAvailable ? "" : (page.flatpakReason || qsTr("Flatpak unavailable")),
                            action: () => page.installFlatpak(app) })
            }
        } else if (item.kind === "android") {
            const app = item.data
            options.note = qsTr("Package: %1").arg(app.packageName || app.key)
            rows.push({ label: qsTr("Open"), icon: "play", action: () => page.launchAndroidApp(app) })
            rows.push({ label: qsTr("Force stop"), icon: "quit", danger: true, action: () => page.stopAndroidApp(app) })
        } else if (item.kind === "android-toggle") {
            const st = page.androidStatus || ({})
            options.note = page.waydroidSummary.detail
            if (st.waydroidInstalled) {
                const canInstall = !!(st.ready || st.initialized)
                rows.push({ label: st.enabled ? qsTr("Turn off Android apps") : qsTr("Turn on Android apps"), icon: "phone",
                            action: () => page.toggleAndroid() })
                rows.push({ label: qsTr("Install local APK / XAPK…"), icon: "download", enabled: canInstall,
                            subtitle: canInstall ? "" : qsTr("Initialize Waydroid first"),
                            action: () => page.startPrompt("install-apk", qsTr("Install Android APK / XAPK"), qsTr("/home/mudos/Downloads/app.apk or app.xapk"), "/home/", null) })
            }
            rows.push({ label: qsTr("Refresh Waydroid status"), icon: "restart", action: () => page.load(true) })
        }
        options.rows = rows
        options.show()
    }

    function startPrompt(mode, title, placeholder, initial, target) {
        promptMode = mode
        promptTitle = title
        promptPlaceholder = placeholder
        promptTarget = target
        typed = initial || ""
        keyboard.visible = true
        keyboard.forceActiveFocus()
    }

    function closePrompt() {
        keyboard.visible = false
        promptMode = ""
        promptTarget = null
        appGrid.forceActiveFocus()
    }

    function submitPrompt() {
        const value = typed.trim()
        const mode = promptMode
        const target = promptTarget
        closePrompt()
        if (!value) return
        if (mode === "media-url" && target) {
            Backend.call("web.setMedia", { appId: target.id, url: value, title: target.title, enabled: true }, (r, err) => {
                if (err) { if (page.shell) page.shell.toast(String(err), "bad"); return }
                page.webApps = (r && r.apps) || []
                page.widevine = !!(r && r.widevine)
                if (page.shell) page.shell.toast(qsTr("Saved %1").arg(target.title), "good")
            })
        } else if (mode === "add-web") {
            const url = /^https?:\/\//i.test(value) ? value : "https://" + value
            const id = "custom-" + Date.now()
            Backend.call("web.setMedia", { appId: id, url: url, title: Web.site(url) || url, enabled: true }, (r, err) => {
                if (err) { if (page.shell) page.shell.toast(String(err), "bad"); return }
                page.webApps = (r && r.apps) || []
                page.widevine = !!(r && r.widevine)
                if (page.shell) page.shell.toast(qsTr("Added web app"), "good")
            })
        } else if (mode === "install-apk") {
            Busy.run("android-apk", qsTr("Installing APK / XAPK…"), "android.installApk", { path: value }, () => {
                if (page.shell) page.shell.toast(qsTr("Installed Android app"), "good")
                page.load(false)
            }, { limit: 180000 })
        }
    }

    Keys.onPressed: (event) => {
        if (sheetOpen) return
        if (event.key === Buttons.y) {
            if (!loading) load(true)
            event.accepted = true
        } else if (standalone && flat && event.key === Qt.Key_Up && !event.isAutoRepeat && topBarLoader.item) {
            topBarLoader.item.enter()
            event.accepted = true
        } else if (standalone && Buttons.is(event, Buttons.b)) {
            if (page.shell) page.shell.pop(page)
            event.accepted = true
        } else if (!flat && (event.key === Buttons.lb || event.key === Buttons.rb)) {
            const delta = event.key === Buttons.lb ? -1 : 1
            const next = categoryRows[categoryIndex + delta]
            if (next) { Sounds.play("chip"); openCategory(next.key) }
            else Sounds.play("edge")
            event.accepted = true
        }
    }

    // Standalone backdrop & top bar when pushed via shell.push() rather than inside TabsHome.
    Backdrop {
        visible: page.standalone
        anchors.fill: parent
    }

    // ---- Panes layout (default & Blades & Liquid panes) ----------------------
    PaneView {
        id: pane
        visible: page.flat
        focus: page.flat
        anchors.fill: parent
        title: qsTr("Apps")
        halved: true
        info: !wide || !page.selectedItem ? null : ({
            kicker: page.selectedItem.sourceLabel || page.activeCategory.text,
            title: page.selectedItem.title || "",
            facts: [
                { icon: page.iconFor(page.selectedItem.glyph), text: page.selectedItem.statusText || "" },
                { icon: "info", text: page.selectedItem.subtitle || "" },
            ].filter(f => !!f.text),
            about: page.selectedItem.description || "",
        })
        rows: page.categoryRows
        at: page.category
        heading: !Theme.bladed && appGrid.activeFocus && page.selectedItem ? page.selectedItem.title : page.activeCategory.text
        detail: page.countLabel(page.currentItems.length)
        hints: page.hints
        hintsOn: !page.sheetOpen && (page.ownHints || page.standalone)
        onOpened: key => page.openCategory(key)
    }

    Loader {
        id: topBarLoader
        active: page.standalone && page.flat
        z: 10
        width: parent.width
        sourceComponent: TopBar {
            area: "apps"
            onLeaving: page.leaveBar()
            onOpened: where => { if (page.shell) page.shell.openArea(where) }
            onPower: { if (page.shell) page.shell.openPowerMenu() }
            onDownloads: { if (page.shell) page.shell.openDownloads() }
        }
    }

    // ---- Non-panes layout fallback (Crossbar, Aqua, etc.) --------------------
    FocusScope {
        id: fallbackChrome
        visible: !page.flat
        focus: !page.flat
        anchors.fill: parent

        Text {
            id: fallbackTitle
            x: Theme.margin
            y: page.standalone ? 56 : page.topInset
            text: qsTr("Apps")
            textFormat: Text.PlainText
            color: Theme.text
            font.family: Theme.displayFont
            font.pixelSize: Theme.textTitle
            font.weight: Theme.displayWeight
        }

        FocusScope {
            id: catBar
            x: Theme.margin
            y: fallbackTitle.y + fallbackTitle.implicitHeight + 24
            width: parent.width - 2 * Theme.margin
            height: 68
            Row {
                spacing: 16
                Repeater {
                    model: page.categoryRows
                    delegate: Item {
                        id: tabChip
                        required property var modelData
                        required property int index
                        readonly property bool on: modelData.key === page.category
                        readonly property bool lit: on && catBar.activeFocus
                        width: Math.max(180, chipLabel.implicitWidth + 48)
                        height: 64
                        ChosenBlock { anchors.fill: parent; chosen: tabChip.lit; inUse: tabChip.on && !tabChip.lit; lift: 0 }
                        Rectangle {
                            visible: !tabChip.on && !tabChip.lit
                            anchors.fill: parent
                            radius: Theme.radius
                            color: Theme.surface
                            border.width: Theme.edge
                            border.color: Theme.rule
                        }
                        Text {
                            id: chipLabel
                            anchors.centerIn: parent
                            text: tabChip.modelData.text
                            textFormat: Text.PlainText
                            color: tabChip.lit ? Theme.selectedText : tabChip.on ? Theme.text : Theme.textDim
                            font.family: Theme.headingFont
                            font.pixelSize: Theme.textSmall
                            font.weight: Theme.labelWeight
                        }
                        TapHandler {
                            onTapped: {
                                Ui.touchMode = true
                                page.openCategory(tabChip.modelData.key)
                                appGrid.forceActiveFocus()
                            }
                        }
                    }
                }
            }
            Keys.onPressed: (event) => {
                if (event.key === Qt.Key_Left || event.key === Qt.Key_Right) {
                    const delta = event.key === Qt.Key_Left ? -1 : 1
                    const next = page.categoryRows[page.categoryIndex + delta]
                    if (next) { Sounds.play("move"); page.openCategory(next.key) }
                    else Sounds.play("edge")
                    event.accepted = true
                } else if (event.key === Qt.Key_Down || Buttons.is(event, Buttons.a)) {
                    Sounds.play("move")
                    appGrid.forceActiveFocus()
                    event.accepted = true
                }
            }
        }

        Item {
            id: fallbackSlot
            anchors {
                left: parent.left; right: parent.right
                top: catBar.bottom; bottom: parent.bottom
                leftMargin: Theme.margin; rightMargin: Theme.margin
                topMargin: 24; bottomMargin: 120
            }
        }

        HintBar {
            visible: !page.sheetOpen && (page.ownHints || page.standalone) && page.hints.length > 0
            anchors { right: parent.right; bottom: parent.bottom; rightMargin: Theme.margin; bottomMargin: 48 }
            hints: page.hints
        }
    }

    // ---- Shared right pane: status banner + app tile grid --------------------
    FocusScope {
        id: rightPane
        parent: page.flat ? pane.slot : fallbackSlot
        anchors.fill: parent
        focus: true

        // Status banner (always shown in Android apps, or when Flatpak is unavailable).
        Rectangle {
            id: statusBanner
            visible: !!page.shownBanner
            x: Theme.bladed ? 0 : (page.flat ? 24 : 0)
            y: 0
            width: Math.max(0, parent.width - x - (page.flat && !Theme.bladed ? 24 : 0))
            height: visible ? bannerCol.implicitHeight + 32 : 0
            radius: Theme.radius
            color: Theme.surface
            border.width: Theme.edge
            border.color: Theme.hard ? Theme.text : Theme.rule

            readonly property color toneColor: !page.shownBanner ? Theme.textDim
                : page.shownBanner.tone === "good" ? Theme.good
                : page.shownBanner.tone === "warn" ? Theme.warn
                : Theme.textDim

            Column {
                id: bannerCol
                anchors { left: parent.left; right: parent.right; top: parent.top; margins: 24; topMargin: 16 }
                spacing: 6
                Row {
                    spacing: 12
                    width: parent.width
                    Rectangle {
                        anchors.verticalCenter: parent.verticalCenter
                        width: 12; height: 12; radius: Theme.radius > 0 ? 6 : 0
                        color: statusBanner.toneColor
                    }
                    Text {
                        text: page.shownBanner ? page.shownBanner.badge : ""
                        textFormat: Text.PlainText
                        color: statusBanner.toneColor
                        font.family: Theme.headingFont
                        font.pixelSize: Theme.textSmall
                        font.weight: Theme.labelWeight
                    }
                    Text {
                        visible: !!page.shownBanner && page.shownBanner.headline !== page.shownBanner.badge
                        text: page.shownBanner ? "·  " + page.shownBanner.headline : ""
                        textFormat: Text.PlainText
                        color: Theme.text
                        font.family: Theme.headingFont
                        font.pixelSize: Theme.textSmall
                        font.weight: Theme.labelWeight
                        elide: Text.ElideRight
                        width: Math.max(0, parent.width - 280)
                    }
                }
                Text {
                    width: parent.width
                    text: page.shownBanner ? page.shownBanner.detail : ""
                    textFormat: Text.PlainText
                    color: Theme.textDim
                    font.family: Theme.font
                    font.pixelSize: Theme.textSmall - 2
                    wrapMode: Text.WordWrap
                    maximumLineCount: 2
                    elide: Text.ElideRight
                }
            }
        }

        GridView {
            id: appGrid
            focus: true
            clip: true
            readonly property real gapX: Theme.bladed ? 0 : 28
            readonly property real gapY: Theme.bladed ? 6 : 28
            readonly property real topOffset: statusBanner.visible ? statusBanner.height + 20 : 0
            readonly property real availWidth: Math.max(320, parent.width - (page.flat && !Theme.bladed ? 48 : 0))
            readonly property int columns: Theme.bladed ? 1 : (page.flat
                ? Math.max(1, Math.min(2, Math.floor((availWidth + gapX) / (560 + gapX))))
                : Math.max(1, Math.min(3, Math.floor((availWidth + gapX) / (520 + gapX)))))
            readonly property real tileWidth: Theme.bladed ? availWidth : Math.floor((availWidth - (columns - 1) * gapX) / columns)
            readonly property real tileHeight: Theme.bladed ? 88 : 224

            x: Theme.bladed ? 0 : (page.flat ? 24 : 0) - gapX / 2
            y: topOffset - (Theme.bladed ? 0 : gapY / 2)
            width: columns * cellWidth + 0.5
            height: Math.max(0, parent.height - y)
            cellWidth: tileWidth + gapX
            cellHeight: tileHeight + gapY
            bottomMargin: Theme.bladed ? 44 : 24
            keyNavigationEnabled: true
            highlightRangeMode: GridView.ApplyRange
            preferredHighlightBegin: 0
            preferredHighlightEnd: Math.max(cellHeight, height - bottomMargin)
            highlightMoveDuration: Theme.normal
            cacheBuffer: 800
            model: page.currentItems
            onCountChanged: if (count && (currentIndex < 0 || currentIndex >= count)) currentIndex = 0

            delegate: Item {
                id: cell
                required property var modelData
                required property int index
                readonly property bool selected: cell.GridView.isCurrentItem && appGrid.activeFocus
                width: appGrid.cellWidth
                height: appGrid.cellHeight
                z: selected ? 2 : 1

                readonly property color pillColor: modelData.statusTone === "good" ? Theme.good
                    : modelData.statusTone === "warn" ? Theme.warn
                    : modelData.statusTone === "accent" ? Theme.accentText
                    : Theme.textDim

                // Blades row presentation.
                Item {
                    visible: Theme.bladed
                    anchors.fill: parent
                    BladeLight { visible: cell.selected; anchors.fill: parent }
                    BladeRule { visible: !cell.selected; width: parent.width - 16; anchors { bottom: parent.bottom; bottomMargin: -3 } }
                    Icon {
                        x: 18
                        anchors.verticalCenter: parent.verticalCenter
                        name: page.iconFor(cell.modelData.glyph)
                        size: 32
                        color: cell.selected ? "#ffffff" : Theme.text
                    }
                    Text {
                        x: 68
                        width: parent.width - 260
                        anchors.verticalCenter: parent.verticalCenter
                        text: cell.modelData.title || ""
                        textFormat: Text.PlainText
                        color: cell.selected ? "#ffffff" : Theme.text
                        font.family: Theme.headingFont
                        font.pixelSize: Theme.textBody
                        font.weight: Theme.labelWeight
                        wrapMode: Text.WordWrap
                        maximumLineCount: 2
                    }
                    Text {
                        anchors { right: parent.right; rightMargin: 20; verticalCenter: parent.verticalCenter }
                        text: cell.modelData.statusText || ""
                        textFormat: Text.PlainText
                        color: cell.selected ? "#ffffff" : cell.pillColor
                        font.family: Theme.headingFont
                        font.pixelSize: Theme.textSmall
                        font.weight: Theme.labelWeight
                    }
                    TapHandler {
                        onTapped: {
                            Ui.touchMode = true
                            appGrid.currentIndex = cell.index
                            appGrid.forceActiveFocus()
                            page.activateItem(cell.modelData)
                        }
                    }
                }

                // Tile card presentation (hard-edged, liquid, and non-panes).
                Item {
                    id: tileWrap
                    visible: !Theme.bladed
                    anchors.centerIn: parent
                    width: appGrid.tileWidth
                    height: appGrid.tileHeight

                    Rectangle {
                        visible: cell.selected && Theme.hard
                        anchors.fill: face
                        anchors { leftMargin: 10; topMargin: 10; rightMargin: -10; bottomMargin: -10 }
                        color: Theme.accent
                    }

                    Item {
                        id: face
                        x: cell.selected ? -3 : 0
                        y: cell.selected ? -5 : 0
                        width: tileWrap.width - 2 * x
                        height: tileWrap.height - 2 * y
                        layer.enabled: Theme.radius > 0
                        layer.effect: ShaderEffect {
                            property size size: Qt.size(width, height)
                            property real radius: Theme.radius
                            property real cut: 0
                            property real saturation: 0
                            property real brightness: 0
                            fragmentShader: "qrc:/shaders/roundmask.frag.qsb"
                        }

                        Rectangle {
                            anchors.fill: parent
                            color: cell.selected ? Theme.surfaceHigh : Theme.surface
                        }

                        // App icon + title + subtitle.
                        Item {
                            anchors { left: parent.left; right: parent.right; top: parent.top; bottom: footStrip.top; margins: 22 }

                            Rectangle {
                                id: iconBox
                                width: 80; height: 80
                                radius: Theme.corner(14)
                                color: Theme.backgroundRaised
                                border.width: Theme.edge
                                border.color: Theme.hard ? Theme.text : Theme.rule
                                anchors.verticalCenter: parent.verticalCenter

                                Image {
                                    id: appArt
                                    anchors { fill: parent; margins: 8 }
                                    source: cell.modelData.artIcon && !Ui.artMissing(cell.modelData.artIcon)
                                        ? "image://art/" + encodeURIComponent(cell.modelData.artIcon) : ""
                                    sourceSize: Qt.size(128, 128)
                                    fillMode: Image.PreserveAspectFit
                                    asynchronous: true
                                    visible: status === Image.Ready
                                    onStatusChanged: if (status === Image.Error && cell.modelData.artIcon) Ui.markArtMissing(cell.modelData.artIcon)
                                }
                                Icon {
                                    anchors.centerIn: parent
                                    visible: appArt.status !== Image.Ready
                                    name: page.iconFor(cell.modelData.glyph)
                                    size: 40
                                    color: cell.selected ? Theme.accentText : Theme.text
                                }
                            }

                            Column {
                                anchors { left: iconBox.right; right: parent.right; verticalCenter: parent.verticalCenter; leftMargin: 20 }
                                spacing: 6
                                Text {
                                    width: parent.width
                                    text: cell.modelData.title || ""
                                    textFormat: Text.PlainText
                                    color: Theme.text
                                    font.family: Theme.headingFont
                                    font.pixelSize: Theme.textBody + 2
                                    font.weight: Theme.labelWeight
                                    wrapMode: Text.WordWrap
                                    maximumLineCount: 2
                                }
                                Text {
                                    width: parent.width
                                    text: cell.modelData.subtitle || ""
                                    textFormat: Text.PlainText
                                    color: Theme.textDim
                                    font.family: Theme.font
                                    font.pixelSize: Theme.textSmall - 2
                                    wrapMode: Text.WordWrap
                                    maximumLineCount: 3
                                }
                            }
                        }

                        // Foot strip matching BlockCard (source on left, status pill on right).
                        Rectangle {
                            id: footStrip
                            anchors { left: parent.left; right: parent.right; bottom: parent.bottom }
                            height: 46
                            color: Theme.backgroundRaised
                            Rectangle { width: parent.width; height: Theme.edge; color: Theme.hard ? Theme.text : Theme.rule }

                            Text {
                                anchors { left: parent.left; leftMargin: 16; verticalCenter: parent.verticalCenter }
                                width: Math.max(0, parent.width - statusBadge.width - 44)
                                text: cell.modelData.sourceLabel || ""
                                textFormat: Text.PlainText
                                color: Theme.textDim
                                font.family: Theme.headingFont
                                font.pixelSize: Theme.textSmall - 4
                                font.weight: Theme.labelWeight
                                elide: Text.ElideRight
                            }

                            Rectangle {
                                id: statusBadge
                                visible: !!(cell.modelData.statusText)
                                anchors { right: parent.right; rightMargin: 12; verticalCenter: parent.verticalCenter }
                                width: badgeWord.implicitWidth + 18
                                height: 28
                                radius: Theme.pill(height)
                                color: cell.modelData.statusTone === "good" ? Theme.fade(Theme.good, 0.18)
                                     : cell.modelData.statusTone === "warn" ? Theme.fade(Theme.warn, 0.18)
                                     : cell.modelData.statusTone === "accent" ? Theme.fade(Theme.accent, 0.18)
                                     : Theme.surface
                                border.width: Theme.hard ? 1 : 0
                                border.color: cell.pillColor

                                Text {
                                    id: badgeWord
                                    anchors.centerIn: parent
                                    text: cell.modelData.statusText || ""
                                    textFormat: Text.PlainText
                                    color: cell.pillColor
                                    font.family: Theme.headingFont
                                    font.pixelSize: Theme.textSmall - 6
                                    font.weight: Theme.labelWeight
                                }
                            }
                        }

                        // Unselected cards recede slightly so focus stands out (BlockCard style).
                        Rectangle {
                            anchors.fill: parent
                            color: "#000000"
                            opacity: cell.selected ? 0 : Theme.cardDim
                            Behavior on opacity { NumberAnimation { duration: Theme.fast } }
                        }

                        Rectangle {
                            visible: Theme.hard
                            anchors.fill: parent
                            color: "transparent"
                            border.width: Theme.edge
                            border.color: Theme.text
                        }
                    }

                    CoverGlass { anchors.fill: face; picture: face; shown: cell.selected }
                    FocusRing { visible: cell.selected && !Theme.hard && !Theme.glassy; anchors.fill: face; radius: Theme.radius }

                    TapHandler {
                        onTapped: {
                            Ui.touchMode = true
                            appGrid.currentIndex = cell.index
                            appGrid.forceActiveFocus()
                            page.activateItem(cell.modelData)
                        }
                    }
                }
            }

            Keys.onPressed: (event) => {
                if (page.sheetOpen) return
                if (page.flat && Nav.fromGrid(appGrid, appGrid.columns, event, pane.toCategories)) return
                if (!page.flat && event.key === Qt.Key_Up && currentIndex < columns) {
                    Sounds.play("move")
                    catBar.forceActiveFocus()
                    event.accepted = true
                    return
                }
                Sounds.step(appGrid, event)
                if (Buttons.is(event, Buttons.a)) {
                    page.activateItem(page.selectedItem)
                    event.accepted = true
                } else if (event.key === Buttons.x && page.selectedItem && page.selectedItem.canOptions) {
                    page.openItemOptions(page.selectedItem)
                    event.accepted = true
                }
            }
        }

        Notice {
            anchors.centerIn: appGrid
            visible: page.loaded && !page.loading && page.currentItems.length === 0
            text: qsTr("No apps in this category yet.")
        }
    }

    // ---- Modal input keyboard (server URL / custom web app / APK path) -------
    Rectangle {
        visible: keyboard.visible
        z: 90
        anchors { fill: parent; topMargin: page.flat ? Theme.barHeight : 0 }
        color: Theme.fade("#000000", 0.8)
        TapHandler { onTapped: page.closePrompt() }
    }
    Rectangle {
        visible: keyboard.visible
        z: 95
        anchors { horizontalCenter: parent.horizontalCenter; bottom: keyboard.top; bottomMargin: 24 - keyboard.height * (1 - keyboard.scale) }
        width: Math.min(parent.width - 2 * Theme.margin, 1100)
        height: 112
        radius: Theme.radius
        color: Theme.surface
        border.color: Theme.hard ? Theme.text : Theme.accent
        border.width: 2
        Column {
            anchors { fill: parent; leftMargin: 28; rightMargin: 28; topMargin: 12; bottomMargin: 12 }
            spacing: 6
            Text {
                width: parent.width
                text: page.promptTitle
                textFormat: Text.PlainText
                color: Theme.textDim
                font.family: Theme.headingFont
                font.pixelSize: Theme.textSmall - 2
                font.weight: Theme.labelWeight
                elide: Text.ElideRight
            }
            Text {
                width: parent.width
                text: page.typed ? page.typed + "▏" : page.promptPlaceholder
                textFormat: Text.PlainText
                color: page.typed ? Theme.text : Theme.textDim
                font.family: Theme.font
                font.pixelSize: Theme.textLarge
                elide: Text.ElideLeft
            }
        }
    }
    OnScreenKeyboard {
        id: keyboard
        visible: false
        z: 95
        anchors { horizontalCenter: parent.horizontalCenter; bottom: parent.bottom; bottomMargin: page.flat ? 147 : 40 }
        scale: Math.min(1, page.width / width)
        transformOrigin: Item.Bottom
        onTyped: (text) => page.typed = page.typed + text
        onBackspace: page.typed = page.typed.slice(0, -1)
        onEnter: page.submitPrompt()
        onClosed: page.closePrompt()
    }

    OptionsSheet {
        id: options
        anchors.fill: parent
        returnFocus: appGrid
    }
    ConfirmDialog {
        id: confirm
        anchors.fill: parent
        returnFocus: appGrid
    }
}
