import QtQuick
import QtQuick.Controls
import Mudos

// Signs in to a provider without a keyboard or mouse.
//  * webview: the provider's own login page, driven by the d-pad (spatial focus)
//    and the on-screen keyboard, or a phone that sends the redirect back.
//  * qr: a code to scan with the provider's phone app.
// Steam takes two codes in a row (twoStep): Code 1 signs in the console's
// library and downloads (Aurelia), Code 2 Valve's own client, which DRM games
// check; that one is the console's own request to Steam, so it shows at once
// and the client finishes setting up in the background. clientOnly: Code 2 alone.
SubPage {
    id: page
    property var provider: ({})
    property var request: null      // {method, url, capture, message, session}
    property var onSignedIn: null
    property string error: ""
    property bool finishing: false
    // A backend-hosted sign-in (Xbox) between pages: its answer is being checked.
    property bool hostBusy: false
    property bool twoStep: provider.id === "steam"
    property bool clientOnly: false
    // "Code 1 of 2" / "Code 2 of 2" (setup numbers Code 2 alone too).
    property bool numbered: twoStep && !clientOnly
    // "account" (Code 1), then "client" (Code 2).
    property string part: clientOnly ? "client" : "account"
    readonly property bool onClient: part === "client"
    category: "accounts"
    pane: web.wanted && !page.phone && !page.error && !page.finishing && !page.hostBusy
        ? null
        : (zone === "settings" && !busyScreen ? ({ title: qsTr("Settings"), rows: Panes.settings, at: category }) : null)
    title: qsTr("Sign in to %1").arg(provider.name || "")
    // Failed (not a form, which shows it and stays): A starts over.
    readonly property bool canRetry: !!error && !retrying && !(request && request.method === "form")
    // Which try this is: an answer to an earlier one, or to a page that has
    // been left, is not this one's.
    property int attempt: 0
    property bool retrying: false
    property var phone: null   // null on console, pending until the companion returns its link
    readonly property bool canSwitch: !!request && request.method === "webview" && !error && !finishing && !hostBusy
    readonly property var phoneHint: ({ button: "select", text: qsTr("Sign in on phone (QR)") })
    hints: canRetry ? [{ button: "a", text: qsTr("Try again") }, { button: "b", text: qsTr("Cancel") }]
           : phone ? [{ button: "y", text: qsTr("Sign in on console") }, { button: "b", text: qsTr("Cancel") }]
           : onClient ? [{ button: "x", text: qsTr("Skip for now") }, { button: "b", text: qsTr("Cancel") }]
           : request && request.method === "form" ? [{ button: "a", text: qsTr("Select") }, { button: "b", text: qsTr("Cancel") }]
           : !canSwitch ? [{ button: "b", text: qsTr("Cancel") }]
           : web.item && web.item.pointer
           ? [{ button: "a", text: qsTr("Click") }, { button: "y", text: qsTr("Keyboard") }, { button: "x", text: qsTr("Hide pointer") }, phoneHint]
           : [{ button: "a", text: qsTr("Select") }, { button: "x", text: qsTr("Pointer") }, { button: "y", text: qsTr("Keyboard") },
              phoneHint, { button: "b", text: qsTr("Cancel") }]

    Component.onCompleted: {
        if (clientOnly) startClient()
        else startAccount()
    }
    function startAccount() {
        const mine = ++page.attempt
        page.error = ""
        page.request = null
        Backend.call("library.signIn", { provider: provider.id }, function (result, err) {
            if (mine !== page.attempt) return
            if (err) page.error = err
            else page.request = result
        })
    }

    // Code 2 of 2: Valve's client, by a code the console asks Steam for itself.
    function startClient() {
        const mine = ++page.attempt
        page.part = "client"
        page.request = null
        page.error = ""
        Backend.call("library.clientSignInQr", { provider: provider.id }, function (result, err) {
            if (mine !== page.attempt) return
            if (err) page.error = err
            else page.request = result
        })
    }
    // Over again, once: the old try is ended first.
    function retry() {
        page.cancelPhone()
        const mine = ++page.attempt
        page.retrying = true
        page.finishing = false
        page.hostBusy = false
        page.error = ""
        page.request = null
        Backend.call(page.onClient ? "library.cancelClientSignIn" : "library.cancelSignIn", { provider: provider.id }, (r, err) => {
            if (mine !== page.attempt) return
            page.retrying = false
            if (err) page.error = err
            else if (page.onClient) page.startClient()
            else page.startAccount()
        })
    }
    // Done: back to whoever opened the page.
    function done(message) {
        if (page.finished) return
        page.finished = true
        page.attempt++
        page.shell.toast(message, "good")
        // Left already (B, and the page is on its way out): it did sign in, but
        // what was to follow, an install say, was called off with it.
        const here = page.StackView.status === StackView.Active || page.StackView.status === StackView.Activating
        if (!here) return
        const next = page.onSignedIn
        page.shell.pop(page)
        if (next) next()
    }
    // Code 1 approved: on to Code 2, unless the client is signed in already
    // (or this console has no Valve client).
    function accountDone(p) {
        if (page.twoStep && p.client && !p.client.signedIn && p.client.qr) {
            // Left with B just before the answer came: no second code for nobody.
            // (Under another page it is still in the stack, and goes on.)
            const stack = page.StackView.view
            if (!stack || !stack.find(item => item === page)) { page.done(page.withoutClient); return }
            page.shell.toast(qsTr("One more code to scan"), "good")
            page.startClient()
            return
        }
        done(qsTr("Signed in to %1").arg(p.name))
    }
    readonly property string withoutClient: qsTr("Signed in to %1. Some games need the second code: do it later in Settings, Accounts.").arg(provider.name || "")
    function skipClient() {
        Backend.call("library.cancelClientSignIn", { provider: provider.id })
        done(page.withoutClient)
    }
    // Chromium can consume a key before it bubbles to the page. Use the
    // web view's own controller interceptor while it owns focus.
    Connections {
        target: Gamepad.interceptor && Gamepad.interceptor.parent === web.item ? Gamepad.interceptor.Keys : null
        function onPressed(event) {
            if (page.canSwitch && !page.phone && Buttons.is(event, Buttons.select)) {
                event.accepted = true
                if (!event.isAutoRepeat) page.startPhone()
            }
        }
    }
    Keys.onPressed: (event) => {
        if (page.phone && Buttons.is(event, Buttons.y)) {
            event.accepted = true
            if (!event.isAutoRepeat) page.cancelPhone()
        } else if (page.canRetry && Buttons.is(event, Buttons.a)) {
            page.retry()
            event.accepted = true
        } else if (page.onClient && Buttons.is(event, Buttons.x)) { page.skipClient(); event.accepted = true }
    }

    function startPhone() {
        const pending = {}
        page.phone = pending
        Backend.call("companion.startSignIn",
                     { provider: provider.id, url: request.url, session: request.session || "" },
                     function (result, err) {
                         if (!page || page.phone !== pending) {
                             if (result && result.token) Backend.call("companion.cancelSignIn", { token: result.token })
                             return
                         }
                         if (err) {
                             page.phone = null
                             page.shell.toast(qsTr("Phone sign-in is unavailable. Try again on the console."), "bad")
                         } else page.phone = result
                     })
    }
    function cancelPhone() {
        if (!page.phone) return
        if (page.phone.token) Backend.call("companion.cancelSignIn", { token: page.phone.token })
        page.phone = null
    }

    // The web view loads what the request names: a hosted sign-in opens with
    // the backend's headers and session, any other the plain URL.
    function openWeb(item) {
        if (!item || !page.request) return
        if (page.request.host) item.hostOpen(page.request.url, Number(page.request.session), page.request.headers || {})
        else item.url = page.request.url
    }

    function complete(captured) {
        if (finishing || phone) return
        finishing = true
        const mine = page.attempt
        Backend.call("library.completeSignIn",
                     { provider: provider.id, captured: captured, session: request.session || "" },
                     function (r, err) {
                         if (mine !== page.attempt || page.finished) return
                         if (err) { page.error = err; page.finishing = false; return }
                         page.done(qsTr("Signed in to %1").arg(page.provider.name))
                     })
    }

    // Leaving before finishing abandons the attempt (stops a pending QR login).
    property bool finished: false
    StackView.onDeactivating: page.cancelPhone()
    StackView.onRemoved: {
        page.attempt++
        page.request = null
        page.cancelPhone()
        if (!finished) Backend.call(onClient ? "library.cancelClientSignIn" : "library.cancelSignIn", { provider: provider.id })
    }

    // The provider reports success itself for QR sign-in.
    Connections {
        target: Backend
        function onNotification(method, params) {
            if (!params || params.provider !== page.provider.id || page.retrying || page.finished) return
            // Code 2's events carry part "client"; Code 1's none.
            if ((params.part === "client") !== page.onClient && method !== "signin.client") return
            if (method === "companion.signInCompleted") {
                if (page.phone && page.phone.token && params.ok) {
                    page.done(qsTr("Signed in to %1").arg(page.provider.name))
                    page.phone = null
                }
            } else if (method === "signin.client") {
                if (page.onClient) page.done(qsTr("Signed in to Steam"))
            } else if (method === "signin.update" && page.request) {    // QR codes rotate; a hosted sign-in moves on
                const next = { url: params.url }
                if (params.session !== undefined) next.session = String(params.session)
                if (params.headers) next.headers = params.headers
                page.request = Object.assign({}, page.request, next)
                page.hostBusy = false
                if (page.request.method === "webview") page.openWeb(web.item)
            } else if (method === "signin.host" && web.item) {
                if (params.op === "context") web.item.hostContext(Number(params.session), params.context)
                else if (params.op === "close") page.hostBusy = true
                else if (params.op === "done") page.complete("hosted")
            } else if (method === "signin.failed") {
                page.cancelPhone()
                page.hostBusy = false
                page.error = params.message
            }
        }
        function onProvidersChanged() {
            if (page.finished || page.onClient || !page.request || page.request.method !== "qr") return
            const p = Backend.providers.find(x => x.id === page.provider.id)
            if (p && p.account) page.accountDone(p)
        }
    }

    Notice {
        visible: !!page.error && !(page.request && page.request.method === "form")
        anchors.centerIn: parent
        maxWidth: parent.width * 0.7
        text: page.error
        color: Theme.text
    }
    Notice {
        anchors.centerIn: parent
        visible: !page.error && (!page.request || page.finishing || page.hostBusy || (!!page.phone && !page.phone.url))
        busy: true
        text: page.request ? qsTr("Signing in…") : qsTr("Getting your sign-in ready…")
    }

    // ---- QR --------------------------------------------------------------
    CodeCard {
        visible: !!url
        title: qsTr("Scan with your phone")
        about: qsTr("Use the same network as your console. This link lasts 10 minutes.")
        url: page.phone ? page.phone.url || "" : ""
        message: url
    }
    CodeCard {
        readonly property bool several: page.twoStep || page.clientOnly
        visible: !page.error && !!page.request && page.request.method === "qr"
        // Two codes: which one this is, and why there are two.
        title: !several ? qsTr("Scan with your phone") : !page.numbered ? qsTr("Scan once more")
               : qsTr("Code %1 of %2").arg(Format.number(page.onClient ? 2 : 1)).arg(Format.number(2))
        about: !page.twoStep || page.clientOnly ? ""
               : page.onClient ? qsTr("Many games check with Steam before they start. This code lets them.")
               : qsTr("Steam asks for two codes, one after the other. The first is for your games and downloads.")
        url: page.request && page.request.method === "qr" ? page.request.url : ""
        message: page.request ? page.request.message || "" : ""
    }

    function toggleKeyboard() {
        if (web.item && typeof web.item.toggleKeyboard === "function") web.item.toggleKeyboard()
        else if (formSignIn && formSignIn.visible && typeof formSignIn.toggleKeyboard === "function") formSignIn.toggleKeyboard()
    }

    // ---- form (server address, pairing code) ---------------------------------
    FormSignIn {
        id: formSignIn
        anchors.fill: parent
        visible: !page.finishing && !!page.request && page.request.method === "form"
        focus: visible
        fields: page.request && page.request.fields ? page.request.fields : []
        message: page.error ? page.error : page.request ? page.request.message : ""
        error: !!page.error
        onSubmitted: (values) => { page.error = ""; page.complete(JSON.stringify(values)) }
    }

    // ---- web view (only created for web sign-in; Chromium is heavy) ------------
    Loader {
        id: web
        x: Theme.panes ? -page.area.x : 0
        y: Theme.panes ? Theme.barHeight - page.area.y : 0
        width: Theme.panes ? page.width : parent.width
        height: Theme.panes ? page.height - Theme.barHeight - Theme.footHeight : parent.height
        readonly property bool wanted: !!page.request && page.request.method === "webview"
        active: wanted && !page.phone && !page.finished && page.StackView.status !== StackView.Deactivating
        visible: active && !page.error && !page.finishing && !page.hostBusy
        focus: visible
        sourceComponent: WebSignIn {
            active: web.visible
            focus: true
            host: page.request.host || null
            capture: page.request.capture
            captureScript: page.request.captureScript || ""
            captureCookieDomain: page.request.captureCookieDomain || ""
            captureCookieNames: page.request.captureCookieNames || []
            Component.onCompleted: page.openWeb(this)
            onCaptured: (value) => page.complete(value)
            onHostMessage: (frame) => Backend.call("library.signInMessage",
                                                   { provider: page.provider.id, message: frame })
            onCancelRequested: page.shell.pop()
        }
    }
}
