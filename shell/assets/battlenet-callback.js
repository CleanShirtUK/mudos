// Observe the publisher's own browser-to-launcher callback without reading
// its credentials or changing any requests. The browser can show a success
// message before the local launcher has received the approval.
(() => {
    if (location.protocol !== "https:" || !/(^|\.)account\.battle\.net$/i.test(location.hostname))
        return;

    const signal = "\u0001mudos-bnet-callback\u0001";
    const report = state => console.log(signal + state);
    function isCallback(rawUrl, method) {
        if (String(method).toUpperCase() !== "POST") return false;
        try {
            const url = new URL(rawUrl, location.href);
            const loopback = ["127.0.0.1", "localhost", "[::1]", "localbattle.net"].includes(url.hostname);
            return loopback && ["http:", "https:"].includes(url.protocol) && !!url.port &&
                url.pathname.startsWith("/login-callback/");
        } catch (_) {
            return false;
        }
    }

    const pending = new WeakMap();
    const open = XMLHttpRequest.prototype.open;
    XMLHttpRequest.prototype.open = function(method, url) {
        pending.set(this, isCallback(url, method));
        return open.apply(this, arguments);
    };
    const send = XMLHttpRequest.prototype.send;
    XMLHttpRequest.prototype.send = function() {
        if (pending.get(this)) {
            report("pending");
            this.addEventListener("loadend", () => {
                report(this.status >= 200 && this.status < 300 ? "received" : "failed");
            }, { once: true });
        }
        return send.apply(this, arguments);
    };

    const originalFetch = window.fetch;
    window.fetch = function(input, init) {
        const url = input instanceof Request ? input.url : input;
        const method = (init && init.method) || (input instanceof Request ? input.method : "GET");
        if (!isCallback(url, method)) return originalFetch.apply(this, arguments);
        report("pending");
        return originalFetch.apply(this, arguments).then(response => {
            report(response.ok ? "received" : "failed");
            return response;
        }, error => {
            report("failed");
            throw error;
        });
    };
})();
