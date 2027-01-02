pragma Singleton
import QtQuick
import QtWebEngine
import Mudos

// What every web page on the console shares: one set of cookies, so a store
// signed in to in one place is signed in to in all of them, and the scripts
// that fit pages to a controller. Made the first time a page is shown, or a
// store is signed out of: Chromium is heavy.
QtObject {
    id: root

    // Prevent websites (notably Microsoft's login.live.com Xbox flow) from
    // reading the controller directly through Chromium's Web Gamepad API while
    // Mudos drives navigation and the on-screen keyboard.
    // No passkeys: Microsoft's sign-in offers "Face, fingerprint, PIN or security
    // key" whenever the page sees WebAuthn, and nothing here can answer it (no
    // platform authenticator, no prompt). Without the API it falls back to the
    // password, a code or the Authenticator app (Xbox UAT 2026-12-21).
    readonly property string noPasskeyScript: "(()=>{const no=()=>Promise.reject(new DOMException('Passkeys are not available here','NotAllowedError'));try{Object.defineProperty(window,'PublicKeyCredential',{value:undefined,configurable:false});}catch(_){}const c=navigator.credentials;if(c){const g=c.get&&c.get.bind(c),m=c.create&&c.create.bind(c);try{c.get=function(o){return o&&o.publicKey?no():g(o);};}catch(_){}try{c.create=function(o){return o&&o.publicKey?no():m(o);};}catch(_){}}})();"
    readonly property string noGamepadScript:
        "(()=>{"
        + "const e=()=>[];"
        + "try{Object.defineProperty(Navigator.prototype,'getGamepads',{value:e,configurable:false});}catch(_){}"
        + "try{Object.defineProperty(navigator,'getGamepads',{value:e,configurable:false});}catch(_){}"
        + "const a=EventTarget.prototype.addEventListener;"
        + "EventTarget.prototype.addEventListener=function(t){"
        + "if(t==='gamepadconnected'||t==='gamepaddisconnected')return;"
        + "return a.apply(this,arguments);};"
        + "})();"

    readonly property var scripts: [{
        name: "mudos-no-gamepad",
        sourceCode: noGamepadScript,
        injectionPoint: WebEngineScript.DocumentCreation,
        worldId: WebEngineScript.MainWorld,
        runsOnSubFrames: true
    }, {
        name: "mudos-no-passkey",
        sourceCode: noPasskeyScript,
        injectionPoint: WebEngineScript.DocumentCreation,
        worldId: WebEngineScript.MainWorld,
        runsOnSubFrames: true
    }]

    readonly property WebEngineProfile profile: WebEngineProfile {
        storageName: "mudos-sso"
        offTheRecord: false
        userScripts.collection: root.scripts
    }

    // Signed out of a store: out of its sites too. The daemon keeps what is
    // still to be forgotten (web.status) until it hears that it was.
    readonly property WebCookies cookies: WebCookies {
        profile: root.profile
        onForgotten: (sites) => Backend.call("web.forgotten", { sites: sites })
    }
    function forget(sites) { if (sites && sites.length) cookies.forget(sites) }
    function clear() { cookies.clear() }

    // What was typed: an address, or else words to search for.
    function address(text) {
        const t = String(text || "").trim()
        if (!t) return ""
        if (/^https?:\/\/\S+$/i.test(t)) return t
        if (/^[^\s\/:?#]+\.[a-z]{2,}(:\d+)?([\/?#]\S*)?$/i.test(t)) return "https://" + t
        return "https://duckduckgo.com/?q=" + encodeURIComponent(t)
    }
    function site(url) {
        const m = /^https?:\/\/([^\/?#:]+)/i.exec(String(url || ""))
        return m ? m[1].replace(/^www\./, "") : ""
    }
}
