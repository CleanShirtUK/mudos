import QtQuick
import QtWebEngine
import Mudos

// A provider's login page, operable with a controller.
//  - d-pad: Chromium spatial navigation between links and fields
//  - A on a text field: opens the on-screen keyboard; otherwise clicks
//  - X: a pointer for anything the d-pad cannot reach (left stick moves,
//    A clicks, right stick scrolls; X again or B puts it away)
//  - Y: keyboard, B: cancel (handled by the page owner)
// When the page lands on a URL matching `capture`, emits `captured` with the
// URL and the page text (some providers return the code in the body).
FocusScope {
    id: root
    property alias url: view.url
    property string capture: ""
    property bool active: false
    signal captured(string value)
    signal cancelRequested()
    signal pageLoadFailed(string reason)
    signal pageLoadStarted()
    property bool observeBattleNetCallback: false
    property bool persistSso: false
    signal battleNetCallback(string state)
    readonly property string battleNetCallbackTag: "\u0001mudos-bnet-callback\u0001"
    property bool pointer: false
    property bool done: false
    property double _lastClickMs: 0
    property string fieldLabel: ""
    property string fieldValue: ""
    property bool fieldMasked: false
    function matches(u) { return !!root.capture && new RegExp(root.capture).test(u) }
    function finish(value) {
        if (done) return
        done = true
        root.captured(value)
    }
    readonly property bool pointerShown: pointer && active && !keyboard.visible

    readonly property string focusCss:
        "*:focus{outline:4px solid #5aa9ff !important;outline-offset:3px !important;}" +
        "html{scroll-behavior:smooth}"

    function syncGamepad() {
        Gamepad.interceptor = active ? interceptor : null
        Gamepad.pointerItem = pointerShown ? root.front : null
    }
    Component.onCompleted: syncGamepad()
    onActiveChanged: Gamepad.interceptor = active ? interceptor : null
    onPointerShownChanged: Gamepad.pointerItem = pointerShown ? root.front : null
    onFrontChanged: if (pointerShown) Gamepad.pointerItem = root.front
    Component.onDestruction: {
        if (Gamepad.interceptor === interceptor) Gamepad.interceptor = null
        if (Gamepad.pointerItem === view || Gamepad.pointerItem === popup) Gamepad.pointerItem = null
    }

    function syncField(reposition) {
        const js = "(function(){"
            + "var e=document.activeElement;if(!e)return null;"
            + "var isInput=e.tagName==='INPUT'||e.tagName==='TEXTAREA';"
            + "var isEd=!!e.isContentEditable;if(!isInput&&!isEd)return null;"
            + "var val=isInput?String(e.value||''):String(e.innerText||'');"
            + "var masked=e.tagName==='INPUT'&&String(e.type||'').toLowerCase()==='password';"
            + "var label=e.getAttribute('aria-label')||e.placeholder||e.name||(masked?'Password':'Text');"
            + (reposition
                ? "if(document.body){"
                  + "if(document.documentElement.dataset.mudosKbPad===undefined)"
                  + "document.documentElement.dataset.mudosKbPad=document.body.style.paddingBottom||'';"
                  + "document.body.style.paddingBottom='480px';}"
                  + "try{e.scrollIntoView({block:'start',inline:'nearest',behavior:'instant'});}catch(_){}"
                  + "try{window.scrollBy(0,-64);}catch(_){}"
                : "")
            + "var r=e.getBoundingClientRect();"
            + "return {value:val,masked:masked,label:String(label).slice(0,32),"
            + "top:r.top,bottom:r.bottom,vh:window.innerHeight||720};})()"
        root.front.runJavaScript(js, function (info) {
            if (!info) return
            root.fieldValue = info.value || ""
            root.fieldMasked = !!info.masked
            root.fieldLabel = info.label || ""
            if (reposition && info.vh > 0) {
                const mid = (info.top + info.bottom) / 2
                keyboard.dockTop = mid > info.vh * 0.52
            }
        })
    }
    function clearFieldPad() {
        root.front.runJavaScript("(function(){"
            + "if(document.body&&document.documentElement.dataset.mudosKbPad!==undefined){"
            + "document.body.style.paddingBottom=document.documentElement.dataset.mudosKbPad;"
            + "delete document.documentElement.dataset.mudosKbPad;}})()")
    }

    function typeText(text) {
        root.fieldValue = root.fieldValue + text
        root.front.runJavaScript("document.execCommand('insertText', false, " + JSON.stringify(text) + ")",
                                 () => root.syncField(false))
    }
    function deleteBack() {
        root.fieldValue = root.fieldValue.slice(0, -1)
        root.front.runJavaScript("document.execCommand('delete')", () => root.syncField(false))
    }

    // The page the controller works on: a popup the site opened, else the main page.
    readonly property WebEngineView front: popup.visible ? popup : view

    function pageLoaded(v, info) {
        const url = info.url.toString()
        if (info.status === WebEngineView.LoadStartedStatus && v === root.front) root.pageLoadStarted()
        if (info.status === WebEngineView.LoadSucceededStatus) {
            v.runJavaScript("(function(){var s=document.createElement('style');s.textContent="
                            + JSON.stringify(root.focusCss) + ";document.head&&document.head.appendChild(s);})()")
            if (root.observeBattleNetCallback && root.isBattleNetLoopback(url))
                root.battleNetCallback("received")
            if (root.matches(url))
                v.runJavaScript("document.body ? document.body.innerText : ''",
                                (body) => root.finish(url + "\n" + (body || "")))
        } else if (info.status === WebEngineView.LoadFailedStatus && root.matches(url)) {
            root.finish(url + "\n")     // the landing page may not load at all; its URL is enough
        } else if (info.status === WebEngineView.LoadFailedStatus && v === root.front) {
            root.pageLoadFailed(info.errorString)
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
        if (!observeBattleNetCallback || !message.startsWith(battleNetCallbackTag)) return
        if (!/^https:\/\/(?:[a-z0-9-]+\.)*(?:battle\.net|blizzard\.com)(?::443)?(?:[/?#]|$)/i.test(v.url.toString())) return
        const state = message.slice(battleNetCallbackTag.length)
        if (["pending", "received", "failed"].includes(state)) battleNetCallback(state)
    }

    WebEngineProfile {
        id: profile
        // Shared SSO profile (cleared on Xbox sign-out) keeps Microsoft sign-in
        // cookies across Xbox and publisher SSO flows; other logins stay ephemeral.
        storageName: root.persistSso ? "mudos-sso" : ""
        offTheRecord: !root.persistSso
        userScripts.collection: root.observeBattleNetCallback ? [{
            name: "mudos-battlenet-callback",
            sourceUrl: "qrc:/qt/qml/Mudos/assets/battlenet-callback.js",
            injectionPoint: WebEngineScript.DocumentCreation,
            worldId: WebEngineScript.MainWorld,
            runsOnSubFrames: true
        }] : []
    }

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
        if (host.userAgent) profile.httpUserAgent = host.userAgent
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
    RequestHeaders { id: headerRule; profile: root.host ? profile : null }

    WebEngineView {
        id: view
        anchors.fill: parent
        focus: !popup.visible
        profile: profile
        settings.focusOnNavigationEnabled: true
        onLoadingChanged: (info) => {
            root.pageLoaded(view, info)
            if (info.status === WebEngineView.LoadSucceededStatus) root.hostLoaded(info.url.toString())
        }
        onUrlChanged: root.urlSeen(url)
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
        anchors.fill: parent
        visible: false
        focus: visible
        profile: profile
        settings.focusOnNavigationEnabled: true
        onLoadingChanged: (info) => root.pageLoaded(popup, info)
        onUrlChanged: root.urlSeen(url)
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
            const now = Date.now()
            if (now - root._lastClickMs < 200) return
            root._lastClickMs = now
            Gamepad.pointerClick()
            root.front.runJavaScript("(function(){var e=document.activeElement;if(!e)return false;" +
                "if(e.isContentEditable||e.tagName==='TEXTAREA')return true;" +
                "return e.tagName==='INPUT'&&['text','email','password','search','tel','url','number',''].indexOf(e.type)>=0})()",
                function (isField) { if (isField) keyboard.open() })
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
            if (event.key === Buttons.x && !event.isAutoRepeat) {
                root.pointer = !root.pointer; event.accepted = true; return
            }
            if (root.pointer) {
                if (event.key === Buttons.b) root.pointer = false
                else if (event.key === Buttons.a && !event.isAutoRepeat) {
                    const now = Date.now()
                    if (now - root._lastClickMs >= 200) {
                        root._lastClickMs = now
                        Gamepad.pointerClick()
                        // A click on a text field brings up the keyboard.
                        root.front.runJavaScript("(function(){var e=document.activeElement;if(!e)return false;" +
                            "if(e.isContentEditable||e.tagName==='TEXTAREA')return true;" +
                            "return e.tagName==='INPUT'&&['text','email','password','search','tel','url','number',''].indexOf(e.type)>=0})()",
                            function (isField) { if (isField) keyboard.open() })
                    }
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
            if (keyboard.visible || root.pointer
                || event.key === Buttons.a || event.key === Buttons.b
                || event.key === Buttons.x || event.key === Buttons.y) {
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
           ? keyboard.y + keyboard.height * keyboard.scale + 8
           : Math.max(8, keyboard.y + keyboard.height * (1 - keyboard.scale) - height - 8)
        width: Math.round(keyboard.width * keyboard.scale)
        height: 52
        radius: 12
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
        y: dockTop ? 12 : Math.max(12, parent.height - height - 12)
        function open() {
            root.fieldValue = ""
            root.fieldLabel = ""
            root.fieldMasked = false
            dockTop = false
            visible = true
            root.syncField(true)
        }
        function close() {
            visible = false
            root.clearFieldPad()
        }
        onTyped: (text) => root.typeText(text)
        onBackspace: root.deleteBack()
        onEnter: {
            close()
            root.front.runJavaScript("(function(){var e=document.activeElement;var f=e&&e.form;" +
                "if(f){if(f.requestSubmit)f.requestSubmit();else f.submit();}})()")
        }
        onClosed: close()
    }
}
