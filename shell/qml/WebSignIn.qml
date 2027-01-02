import QtQuick
import QtWebEngine
import Mudos

// A provider's login page, operable with a controller.
//  - d-pad: Chromium spatial navigation between links and fields
//  - A on a text field: opens the on-screen keyboard; otherwise clicks
//  - X: a pointer for anything the d-pad cannot reach (in browsing mode:
//    right stick moves, left stick scrolls, A/RT left-click, LT right-click,
//    R3 middle-click, d-pad arrow keys, LB/RB page scroll; in sign-in mode:
//    left stick moves, A clicks, right stick scrolls; X again or B puts it away)
//  - Y: keyboard, B: cancel (handled by the page owner)
// When the page lands on a URL matching `capture`, emits `captured` with the
// URL and the page text (some providers return the code in the body).
FocusScope {
    id: root
    property alias url: view.url
    property string capture: ""
    property string captureScript: ""
    property string captureCookieDomain: ""
    property var captureCookieNames: []
    property bool _awaitingCookie: false
    property string _pendingError: ""
    property bool allowCaptureProbe: false
    property bool active: false
    signal captured(string value)
    signal captureProbe(string payload)
    signal cancelRequested()
    signal pageLoadFailed(string reason)
    signal pageLoadStarted()
    property bool observeBattleNetCallback: false
    property bool shared: true          // the cookies every page shares (Web)
    // The web browser (BrowserPage): goes back through its pages, scrolls with
    // the bumpers, plays films on the whole screen and opens web pages only.
    property bool browsing: false
    property bool fullScreen: false
    signal menuRequested()
    function goBack() {
        if (fullScreen) { front.triggerWebAction(WebEngineView.ExitFullScreen); fullScreen = false; return true }
        if (popup.visible) { if (popup.canGoBack) popup.goBack(); else closePopup(); return true }
        if (view.canGoBack) { view.goBack(); return true }
        return false
    }
    function closePopup() { popup.visible = false; popup.url = "about:blank"; view.forceActiveFocus() }
    function allowed(request) {
        if (!browsing || /^(https?|about|blob|data):/i.test(request.url.toString())) return true
        request.reject()
        return false
    }
    function scrollPage(way) {
        front.runJavaScript("(function(){var e=document.activeElement;while(e&&e!==document.body&&!(e.scrollHeight>e.clientHeight+8&&/auto|scroll/.test(getComputedStyle(e).overflowY)))e=e.parentElement;"
                            + "(e&&e!==document.body?e:window).scrollBy({top:" + way + "*innerHeight*0.8,behavior:'smooth'})})()")
    }
    signal battleNetCallback(string state)
    readonly property string battleNetCallbackTag: "\u0001mudos-bnet-callback\u0001"
    readonly property string captureTag: "\u0001mudos-capture\u0001"
    property bool pointer: browsing
    property bool done: false
    property double _lastClickMs: 0
    property string fieldLabel: ""
    property string fieldValue: ""
    property bool fieldMasked: false
    function matches(u) { return !!root.capture && new RegExp(root.capture).test(u) }
    function finish(value) {
        if (done) return
        done = true
        _awaitingCookie = false
        cookieWaitTimer.stop()
        root.captured(value)
    }
    function hasCapturedCookie() {
        const bag = cookieCapture.cookies || {}
        const names = root.captureCookieNames || []
        for (let i = 0; i < names.length; ++i) {
            const val = bag[names[i]]
            if (typeof val === "string" && val.length > 0) return true
        }
        return false
    }
    function finishWithCookies() {
        if (!hasCapturedCookie()) return false
        cookieWaitTimer.stop()
        root._awaitingCookie = false
        root.finish(JSON.stringify({ cookies: cookieCapture.cookies }))
        return true
    }
    function isUnsafeRedirect(info) {
        return info.errorCode === -311 || /unsafe.?redirect/i.test(String(info.errorString || ""))
    }
    readonly property bool pointerShown: pointer && active && !keyboard.visible
    readonly property real kbDockHeight: keyboard.visible ? Math.round(keyboard.visualHeight + fieldPreview.height + 24) : 0

    readonly property string focusCss:
        "*:focus{outline:4px solid #5aa9ff !important;outline-offset:3px !important;}" +
        "html{scroll-behavior:smooth}"

    function syncGamepad() {
        Gamepad.interceptor = active ? interceptor : null
        Gamepad.pointerItem = pointerShown ? root.front : null
        Gamepad.pointerKbmMode = root.browsing && root.pointerShown
    }
    Component.onCompleted: {
        if (root.browsing) root.pointer = true
        syncGamepad()
    }
    onActiveChanged: {
        Gamepad.interceptor = active ? interceptor : null
        Gamepad.pointerKbmMode = root.browsing && root.pointerShown
    }
    onPointerShownChanged: {
        Gamepad.pointerItem = pointerShown ? root.front : null
        Gamepad.pointerKbmMode = root.browsing && root.pointerShown
    }
    onBrowsingChanged: Gamepad.pointerKbmMode = root.browsing && root.pointerShown
    onFrontChanged: if (pointerShown) Gamepad.pointerItem = root.front
    Component.onDestruction: {
        agentBack()
        if (Gamepad.interceptor === interceptor) Gamepad.interceptor = null
        if (Gamepad.pointerItem === view || Gamepad.pointerItem === popup) {
            Gamepad.pointerItem = null
            Gamepad.pointerKbmMode = false
        }
    }

    function clickPointer() {
        const now = Date.now()
        if (now - root._lastClickMs < 200) return
        root._lastClickMs = now
        Gamepad.pointerClick()
        // A click on a text field brings up the keyboard.
        root.front.runJavaScript("(function(){var e=document.activeElement;if(!e)return false;" +
            "if(e.isContentEditable||e.tagName==='TEXTAREA')return true;" +
            "return e.tagName==='INPUT'&&['text','email','password','search','tel','url','number',''].indexOf(e.type)>=0})()",
            function (isField) { if (isField) keyboard.open() })
    }

    function syncField(focusAndScroll) {
        const js = "(function(){"
            + "function isEditable(el){if(!el)return false;"
            + "if(el.isContentEditable||el.tagName==='TEXTAREA')return true;"
            + "return el.tagName==='INPUT'&&['text','email','password','search','tel','url','number',''].indexOf((el.type||'').toLowerCase())>=0;}"
            + "var e=document.activeElement;"
            + (focusAndScroll
                ? "if(!isEditable(e)){"
                  + "var list=document.querySelectorAll('input,textarea,[contenteditable=true]');"
                  + "for(var i=0;i<list.length;i++){var c=list[i];"
                  + "if(isEditable(c)&&(c.offsetWidth>0||c.offsetHeight>0)&&!c.disabled&&!c.readOnly){c.focus();e=c;break;}}}"
                : "")
            + "if(!isEditable(e))return null;"
            + "var val=(e.tagName==='INPUT'||e.tagName==='TEXTAREA')?String(e.value||''):String(e.innerText||'');"
            + "var masked=e.tagName==='INPUT'&&String(e.type||'').toLowerCase()==='password';"
            + "var label=e.placeholder||e.name||e.getAttribute('aria-label')||(masked?'Password':'Text');"
            + (focusAndScroll
                ? "try{e.scrollIntoView({block:'center',inline:'nearest',behavior:'instant'});}catch(_){}"
                : "")
            + "return {value:val,masked:masked,label:String(label).trim().slice(0,28)};})()"
        root.front.runJavaScript(js, function (info) {
            if (!info) return
            root.fieldValue = info.value || ""
            root.fieldMasked = !!info.masked
            root.fieldLabel = info.label || ""
        })
    }

    Timer {
        id: scrollResyncTimer
        interval: 140
        repeat: false
        onTriggered: if (keyboard.visible) root.syncField(true)
    }

    function typeText(text) {
        root.front.runJavaScript("document.execCommand('insertText', false, " + JSON.stringify(text) + ")",
                                 () => root.syncField(false))
    }
    function deleteBack() {
        root.front.runJavaScript("document.execCommand('delete')", () => root.syncField(false))
    }

    // The page the controller works on: a popup the site opened, else the main page.
    readonly property WebEngineView front: popup.visible ? popup : view

    function pageLoaded(v, info) {
        const url = info.url.toString()
        if (info.status === WebEngineView.LoadStartedStatus && v === root.front) {
            cookieWaitTimer.stop()
            root._awaitingCookie = false
            root.pageLoadStarted()
        }
        if (info.status === WebEngineView.LoadSucceededStatus) {
            v.runJavaScript("(function(){var s=document.createElement('style');s.textContent="
                            + JSON.stringify(root.focusCss) + ";document.head&&document.head.appendChild(s);})()")
            if (root.observeBattleNetCallback && root.isBattleNetLoopback(url))
                root.battleNetCallback("received")
            if (root.matches(url)) {
                if (root.captureScript)
                    v.runJavaScript(root.captureScript)
                else
                    v.runJavaScript("document.body ? document.body.innerText : ''",
                                    (body) => root.finish(url + "\n" + (body || "")))
            }
        } else if (info.status === WebEngineView.LoadFailedStatus && root.matches(url) && !root.captureScript) {
            root.finish(url + "\n")     // the landing page may not load at all; its URL is enough
        } else if (info.status === WebEngineView.LoadFailedStatus && root.captureCookieDomain && root.isUnsafeRedirect(info)) {
            if (root.finishWithCookies()) return
            const safeUrl = url.split("?")[0].split("#")[0]
            root._pendingError = String(info.errorString || "").replace(/\$1/g, safeUrl)
            root._awaitingCookie = true
            cookieWaitTimer.restart()
        } else if (info.status === WebEngineView.LoadFailedStatus && v === root.front) {
            const safeUrl = url.split("?")[0].split("#")[0]
            root.pageLoadFailed(String(info.errorString || "").replace(/\$1/g, safeUrl))
        }
    }
    // Redirects carrying the code in the URL are enough on their own.
    function urlSeen(u) {
        u = u.toString()
        if (root.matches(u) && /[?&]code=/.test(u)) root.finish(u + "\n")
    }

    function isBattleNetLoopback(u) {
        return /^https?:\/\/(?:127\.0\.0\.1|localhost|\[::1\]|(?:[a-z0-9-]+\.)*localbattle\.net):\d+(?:\/|$|\?)/i.test(u)
    }

    function callbackMessage(v, message) {
        if (message.startsWith(captureTag)) {
            const payload = message.slice(captureTag.length)
            if (root.captureScript && root.matches(v.url.toString()))
                root.finish(v.url.toString() + "\n" + payload)
            else if (root.allowCaptureProbe)
                root.captureProbe(payload)
            return
        }
        if (!observeBattleNetCallback || !message.startsWith(battleNetCallbackTag)) return
        if (!/^https:\/\/(?:[a-z0-9-]+\.)*(?:battle\.net|blizzard\.com)(?::443)?(?:[/?#]|$)/i.test(v.url.toString())) return
        const state = message.slice(battleNetCallbackTag.length)
        if (["pending", "received", "failed"].includes(state)) battleNetCallback(state)
    }

    function toggleKeyboard() {
        if (keyboard.visible) keyboard.close()
        else keyboard.open()
    }
    function runCaptureProbe(script) {
        if (!script || !root.allowCaptureProbe) return
        root.front.runJavaScript(script)
    }

    // Battle.net's own one-time sign-in: nothing kept, and its callback watched.
    WebEngineProfile {
        id: once
        offTheRecord: true
        userScripts.collection: root.shared ? [] : Web.scripts.concat(root.observeBattleNetCallback ? [{
            name: "mudos-battlenet-callback",
            sourceUrl: "qrc:/qt/qml/Mudos/assets/battlenet-callback.js",
            injectionPoint: WebEngineScript.DocumentCreation,
            worldId: WebEngineScript.MainWorld,
            runsOnSubFrames: true
        }] : [])
    }
    readonly property WebEngineProfile cookieJar: root.shared ? Web.profile : once
    property string _usualAgent: ""     // what the shared pages say they are, put back after a hosted one
    function agentBack() { if (_usualAgent) { cookieJar.httpUserAgent = _usualAgent; _usualAgent = "" } }

    // ---- a page hosted for a backend's own sign-in -------------------------
    // Xodus (Xbox) signs in through Microsoft's Windows sign-in page, which
    // talks to its host through window.external.notify and expects certain
    // request headers. The backend says what to open (hostOpen); the page's
    // messages go back to it as hostMessage frames; its answers come in
    // through hostContext. Tokens never pass through the shell's own state.
    property var host: null             // {protocol, userAgent}
    property int hostSession: 0
    signal hostMessage(var frame)       // {type: "ipc", session, payload}
    readonly property string hostTag: "\u0001mudos-host\u0001"
    readonly property string hostCaps: '{"PrivatePropertyBag":1,"PasswordlessConnect":1,"PreferAssociate":1,"ChromelessUI":0}'
    function hostTrusted(u) {
        const m = /^https:\/\/([^\/?#:]+)/.exec(u.toString())
        return !!m && /(^|\.)(live\.com|microsoft\.com|microsoftonline\.com|xboxlive\.com|xbox\.com)$/.test(m[1])
    }
    function hostOpen(url, session, headers) {
        if (!host) return
        if (host.userAgent) {
            if (!_usualAgent) _usualAgent = cookieJar.httpUserAgent
            cookieJar.httpUserAgent = host.userAgent
        }
        view.userScripts.collection = [{
            name: "mudos-host-bridge",
            sourceCode: "window.external={notify:function(m){console.log(" + JSON.stringify(hostTag) + "+String(m))}};",
            injectionPoint: WebEngineScript.DocumentCreation,
            worldId: WebEngineScript.MainWorld,
            runsOnSubFrames: false
        }]
        hostSession = session
        view.zoomFactor = 1.5           // the page is laid out for a 500x700 window
        headerRule.headers = headers || {}
        headerRule.url = url
        view.url = url
    }
    function hostContext(session, context) {
        if (!host || session !== hostSession) return
        const msg = { type: "callback", value: { name: "CloudExperienceHost.getContext",
            args: ["CloudExperienceHost", "TokenBroker", "TokenBroker", hostCaps], context: context } }
        view.runJavaScript("(function(m){var f=window['CloudExperienceHost.Bridge.dispatchMessage'];if(f)f(m)})("
                           + JSON.stringify(JSON.stringify(msg)) + ")")
    }
    function hostLoaded(url) {
        // The finished sign-in posts back to post.srf; its ServerData carries the tokens.
        if (!host || !url.startsWith("https://login.live.com/ppsecure/post.srf")) return
        const session = hostSession
        view.runJavaScript("typeof ServerData === 'undefined' ? '' : JSON.stringify(ServerData)", function (data) {
            if (data && session === root.hostSession)
                root.hostMessage({ type: "ipc", session: session, payload: data })
        })
    }
    RequestHeaders { id: headerRule; profile: root.host ? root.cookieJar : null }
    CookieCapture {
        id: cookieCapture
        profile: root.captureCookieDomain ? root.cookieJar : null
        domain: root.captureCookieDomain
        names: root.captureCookieNames
        onCookiesChanged: {
            if (root._awaitingCookie) root.finishWithCookies()
        }
    }
    Timer {
        id: cookieWaitTimer
        interval: 2500
        repeat: false
        onTriggered: {
            if (!root._awaitingCookie) return
            if (root.finishWithCookies()) return
            root._awaitingCookie = false
            root.pageLoadFailed(root._pendingError || qsTr("Sign-in redirect failed."))
        }
    }

    WebEngineView {
        id: view
        anchors {
            left: parent.left; right: parent.right
            top: parent.top; bottom: parent.bottom
            topMargin: keyboard.visible && keyboard.dockTop ? root.kbDockHeight : 0
            bottomMargin: keyboard.visible && !keyboard.dockTop ? root.kbDockHeight : 0
        }
        focus: !popup.visible
        profile: root.cookieJar
        settings.focusOnNavigationEnabled: true
        onLoadingChanged: (info) => {
            root.pageLoaded(view, info)
            if (info.status === WebEngineView.LoadSucceededStatus) root.hostLoaded(info.url.toString())
        }
        settings.fullScreenSupportEnabled: root.browsing
        onFullScreenRequested: (request) => { root.fullScreen = request.toggleOn; request.accept() }
        onNavigationRequested: (request) => {
            if (!root.allowed(request)) return
            const u = request.url.toString()
            if (root.matches(u) && /[?&]code=/.test(u)) {
                request.reject()
                root.finish(u + "\n")
            }
        }
        onUrlChanged: root.urlSeen(url)
        onCertificateError: (cert) => {
            if (root.observeBattleNetCallback && root.isBattleNetLoopback(cert.url.toString()))
                cert.acceptCertificate()
            else
                cert.rejectCertificate()
        }
        onJavaScriptConsoleMessage: (level, message, lineNumber, sourceID) => {
            root.callbackMessage(view, message)
            if (!root.host || !message.startsWith(root.hostTag) || !root.hostTrusted(view.url)) return
            root.hostMessage({ type: "ipc", session: root.hostSession, payload: message.slice(root.hostTag.length) })
        }
        // Sites sign in through popups that report back to this page and then
        // close themselves: give them a real window (stacked on top) so that works.
        onNewWindowRequested: (request) => {
            popup.visible = true
            request.openIn(popup)
            popup.forceActiveFocus()
        }
    }
    WebEngineView {
        id: popup
        anchors {
            left: parent.left; right: parent.right
            top: parent.top; bottom: parent.bottom
            topMargin: keyboard.visible && keyboard.dockTop ? root.kbDockHeight : 0
            bottomMargin: keyboard.visible && !keyboard.dockTop ? root.kbDockHeight : 0
        }
        visible: false
        focus: visible
        profile: root.cookieJar
        settings.focusOnNavigationEnabled: true
        onLoadingChanged: (info) => root.pageLoaded(popup, info)
        settings.fullScreenSupportEnabled: root.browsing
        onFullScreenRequested: (request) => { root.fullScreen = request.toggleOn; request.accept() }
        onNavigationRequested: (request) => {
            if (!root.allowed(request)) return
            const u = request.url.toString()
            if (root.matches(u) && /[?&]code=/.test(u)) {
                request.reject()
                root.finish(u + "\n")
            }
        }
        onUrlChanged: root.urlSeen(url)
        onCertificateError: (cert) => {
            if (root.observeBattleNetCallback && root.isBattleNetLoopback(cert.url.toString()))
                cert.acceptCertificate()
            else
                cert.rejectCertificate()
        }
        onJavaScriptConsoleMessage: (level, message, lineNumber, sourceID) => root.callbackMessage(popup, message)
        onNewWindowRequested: (request) => popup.url = request.requestedUrl
        onWindowCloseRequested: {
            popup.visible = false
            view.forceActiveFocus()
        }
    }

    Connections {
        target: Gamepad
        // Steam Deck / DualSense trackpad motion automatically reveals and steers the cursor (#28)
        function onTouchpadPointerUsed() {
            if (!root.active || keyboard.visible) return
            if (!root.pointer) root.pointer = true
        }
        function onTouchpadClicked() {
            if (!root.active || keyboard.visible) return
            if (!root.pointer) root.pointer = true
            root.clickPointer()
        }
    }

    // Sees controller presses before the page does.
    Item {
        id: interceptor
        visible: root.visible
        Keys.onPressed: (event) => {
            if (keyboard.visible) {
                keyboard.handle(event.key)     // the keyboard owns every button while open
                event.accepted = true
                return
            }
            if (root.browsing && [Buttons.start, Buttons.lb, Buttons.rb].includes(event.key)) {
                if (event.key !== Buttons.start) root.scrollPage(event.key === Buttons.lb ? -1 : 1)
                else if (!event.isAutoRepeat) root.menuRequested()
                event.accepted = true; return
            }
            if (event.key === Buttons.x && !event.isAutoRepeat) {
                root.pointer = !root.pointer; event.accepted = true; return
            }
            if (root.pointer) {
                if (event.key === Buttons.b) {
                    if (root.browsing) root.cancelRequested()
                    else root.pointer = false
                } else if ((event.key === Buttons.a || event.key === Buttons.rt) && !event.isAutoRepeat) {
                    root.clickPointer()
                } else if (event.key === Buttons.lt && !event.isAutoRepeat) {
                    const now = Date.now()
                    if (now - root._lastClickMs >= 200) {
                        root._lastClickMs = now
                        Gamepad.pointerRightClick()
                    }
                } else if (event.key === Gamepad.KeyR3 && !event.isAutoRepeat) {
                    const now = Date.now()
                    if (now - root._lastClickMs >= 200) {
                        root._lastClickMs = now
                        Gamepad.pointerMiddleClick()
                    }
                } else if (event.key === Qt.Key_Up || event.key === Qt.Key_Down
                           || event.key === Qt.Key_Left || event.key === Qt.Key_Right) {
                    event.accepted = false
                    return
                }
                if (event.key !== Buttons.y) { event.accepted = true; return }
            }
            if (event.key === Buttons.b) { root.cancelRequested(); event.accepted = true; return }
            if (event.key === Buttons.y) { keyboard.open(); event.accepted = true; return }
            if (event.key === Buttons.a && !event.isAutoRepeat) {
                // On a text field A opens the keyboard; elsewhere let it click (debounced so SSO buttons never double-fire #27).
                event.accepted = true
                const now = Date.now()
                if (now - root._lastClickMs < 220) return
                root._lastClickMs = now
                root.front.runJavaScript("(function(){var e=document.activeElement;if(!e)return false;" +
                    "if(e.isContentEditable)return true;if(e.tagName==='TEXTAREA')return true;" +
                    "if(e.tagName!=='INPUT')return false;" +
                    "return ['text','email','password','search','tel','url','number',''].indexOf(e.type)>=0})()",
                    function (isField) {
                        if (isField) keyboard.open()
                        else root.front.runJavaScript("document.activeElement && document.activeElement.click()")
                    })
            }
        }
        // Always accept KeyRelease for buttons handled on KeyPress so Chromium never fires a second click on keyup (#27)
        Keys.onReleased: (event) => {
            if (root.pointer && (event.key === Qt.Key_Up || event.key === Qt.Key_Down
                                 || event.key === Qt.Key_Left || event.key === Qt.Key_Right)) {
                event.accepted = false
                return
            }
            if (keyboard.visible || root.pointer
                || event.key === Buttons.a || event.key === Buttons.b
                || event.key === Buttons.x || event.key === Buttons.y
                || event.key === Buttons.lt || event.key === Buttons.rt
                || event.key === Gamepad.KeyR3) {
                event.accepted = true
            }
        }
    }

    // The pointer's cursor (drawn by us: there is no system cursor here).
    Item {
        visible: root.pointerShown
        x: view.x + Gamepad.pointerPos.x - 14
        y: view.y + Gamepad.pointerPos.y - 14
        z: 10
        Rectangle {
            width: 28; height: 28; radius: 14
            color: Theme.fade(Theme.accent, 0.25)
            border.color: "white"
            border.width: 3
        }
        Rectangle { x: 11; y: 11; width: 6; height: 6; radius: 3; color: "white" }
    }

    // Live typed-text preview attached to the keyboard so the active input
    // stays readable even on compact screens or complex login pages.
    Rectangle {
        id: fieldPreview
        visible: keyboard.visible
        z: 21
        anchors.horizontalCenter: parent.horizontalCenter
        y: keyboard.dockTop
           ? keyboard.y + keyboard.visualHeight + 6
           : Math.max(6, keyboard.y + keyboard.height * (1 - keyboard.scale) - height - 6)
        width: Math.round(keyboard.width * keyboard.scale)
        height: 48
        radius: 10
        color: "transparent"
        PanelSurface { anchors.fill: parent; solid: true }
        Row {
            anchors { fill: parent; leftMargin: 20; rightMargin: 20 }
            spacing: 14
            Text {
                anchors.verticalCenter: parent.verticalCenter
                visible: !!root.fieldLabel
                text: root.fieldLabel + ":"
                color: Theme.textDim
                font.family: Theme.font
                font.pixelSize: Theme.textSmall
            }
            Text {
                anchors.verticalCenter: parent.verticalCenter
                width: parent.width - (root.fieldLabel ? x : 0)
                text: (root.fieldMasked ? "•".repeat(root.fieldValue.length) : root.fieldValue) + "▏"
                color: Theme.text
                font.family: Theme.font
                font.pixelSize: Theme.textBody
                elide: Text.ElideLeft
            }
        }
    }

    OnScreenKeyboard {
        id: keyboard
        visible: false
        canFlipDock: true
        anchors.horizontalCenter: parent.horizontalCenter
        scale: parent.width > 0 ? Math.min(1, (parent.width - 24) / width) : 1
        transformOrigin: dockTop ? Item.Top : Item.Bottom
        y: dockTop ? 8 : Math.max(8, parent.height - height - 8)
        onDockTopChanged: if (visible) scrollResyncTimer.restart()
        function open() {
            root.fieldValue = ""
            root.fieldLabel = ""
            root.fieldMasked = false
            dockTop = false
            visible = true
            root.syncField(true)
            scrollResyncTimer.restart()
        }
        function close() {
            scrollResyncTimer.stop()
            visible = false
        }
        onTyped: (text) => root.typeText(text)
        onBackspace: root.deleteBack()
        onEnter: {
            close()
            root.front.runJavaScript("(function(){var e=document.activeElement;if(!e)return;"
                + "var ev=new KeyboardEvent('keydown',{key:'Enter',code:'Enter',keyCode:13,which:13,bubbles:true,cancelable:true});"
                + "var ok=e.dispatchEvent(ev);"
                + "e.dispatchEvent(new KeyboardEvent('keyup',{key:'Enter',code:'Enter',keyCode:13,which:13,bubbles:true}));"
                + "var f=e.form;if(ok&&f){if(f.requestSubmit)f.requestSubmit();else f.submit();}})()")
        }
        onClosed: close()
    }
}
