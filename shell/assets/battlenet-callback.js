// Observe the publisher's own browser-to-launcher callback without reading
// its credentials or changing any requests. The browser can show a success
// message before the local launcher has received the approval.
(() => {
    if (location.protocol !== "https:" || !/(^|\.)(battle\.net|blizzard\.com)$/i.test(location.hostname))
        return;

    const signal = "\u0001mudos-bnet-callback\u0001";
    const report = state => console.log(signal + state);
    const onAuthPage = /^(?:[a-z0-9-]+\.)*(?:account|oauth)\.battle\.net$/i.test(location.hostname) ||
        /\/(?:login|oauth|authorize)\b/i.test(location.pathname || "");

    function isLoopbackHost(hostname) {
        const host = String(hostname || "").toLowerCase();
        return host === "127.0.0.1" || host === "localhost" || host === "[::1]" ||
            host === "localbattle.net" || host.endsWith(".localbattle.net");
    }

    function isCallback(rawUrl, method) {
        const verb = String(method || "GET").toUpperCase();
        if (verb !== "POST" && verb !== "GET") return false;
        try {
            const url = new URL(rawUrl, location.href);
            if (!isLoopbackHost(url.hostname) || !["http:", "https:"].includes(url.protocol) || !url.port)
                return false;
            const path = url.pathname || "/";
            return /^\/(?:login-callback|callback|oauth|auth)(?:\/|$)/i.test(path) || onAuthPage;
        } catch (_) {
            return false;
        }
    }

    function describe(rawUrl) {
        try {
            const url = new URL(rawUrl, location.href);
            return `${url.protocol}//${url.hostname}:${url.port}${url.pathname.split("/").slice(0, 2).join("/")}`;
        } catch (_) {
            return "loopback";
        }
    }

    const pending = new WeakMap();
    const open = XMLHttpRequest.prototype.open;
    XMLHttpRequest.prototype.open = function(method, url) {
        const match = isCallback(url, method);
        pending.set(this, match ? { verb: String(method || "GET").toUpperCase(), target: describe(url) } : null);
        return open.apply(this, arguments);
    };
    const send = XMLHttpRequest.prototype.send;
    XMLHttpRequest.prototype.send = function() {
        const info = pending.get(this);
        if (info) {
            report("pending");
            this.addEventListener("loadend", () => {
                const ok = this.status >= 200 && this.status < 400;
                console.info("Battle.net callback XHR", info.verb, info.target, "status", this.status);
                report(ok ? "received" : "failed");
            }, { once: true });
        }
        return send.apply(this, arguments);
    };

    if (typeof window.fetch === "function") {
        const originalFetch = window.fetch;
        window.fetch = function(input, init) {
            const url = typeof Request !== "undefined" && input instanceof Request ? input.url : input;
            const method = (init && init.method) ||
                (typeof Request !== "undefined" && input instanceof Request ? input.method : "GET");
            if (!isCallback(url, method)) return originalFetch.apply(this, arguments);
            const target = describe(url);
            report("pending");
            return originalFetch.apply(this, arguments).then(response => {
                // Opaque responses (mode: "no-cors") have ok === false and status === 0
                // even when the local launcher received the callback.
                const ok = !!(response && (response.ok || response.type === "opaque" ||
                    (response.status >= 200 && response.status < 400)));
                console.info("Battle.net callback fetch", String(method || "GET").toUpperCase(), target,
                    "status", response ? response.status : 0, "type", response ? response.type : "");
                report(ok ? "received" : "failed");
                return response;
            }, error => {
                console.info("Battle.net callback fetch failed", String(method || "GET").toUpperCase(), target);
                report("failed");
                throw error;
            });
        };
    }

    if (typeof navigator !== "undefined" && typeof navigator.sendBeacon === "function") {
        const originalBeacon = navigator.sendBeacon.bind(navigator);
        navigator.sendBeacon = function(url, data) {
            if (!isCallback(url, "POST")) return originalBeacon(url, data);
            report("pending");
            const queued = originalBeacon(url, data);
            console.info("Battle.net callback sendBeacon", describe(url), "queued", queued);
            report(queued ? "received" : "failed");
            return queued;
        };
    }

    if (typeof PerformanceObserver !== "undefined") {
        try {
            const observer = new PerformanceObserver(list => {
                for (const entry of list.getEntries()) {
                    const initiator = entry.initiatorType || "";
                    if (initiator === "xmlhttprequest" || initiator === "fetch" || initiator === "beacon")
                        continue;
                    if (isCallback(entry.name, "GET")) {
                        console.info("Battle.net callback resource", initiator, describe(entry.name));
                        report("received");
                    }
                }
            });
            observer.observe({ type: "resource", buffered: true });
        } catch (_) {
            // PerformanceObserver is best-effort only.
        }
    }
})();
