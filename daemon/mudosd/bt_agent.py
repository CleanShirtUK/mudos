"""A BlueZ pairing agent for one controller, while Mudos pairs it.

Run as a program: `python3 bt_agent.py AA:BB:CC:DD:EE:FF [seconds]`.

Pairing needs an agent to answer BlueZ's questions ("confirm this pairing",
"may this device connect"). `bluetoothctl pair` run as a single command
registers none, so a controller asking for confirmation (the Xbox Wireless
Controller, BLE "just works") was refused over and over: "No agent available
for request type 2". This agent says yes, with no input or output on the
console, and only for the controller being paired: any other device's
request is refused, so nothing else can pair while it listens. It exits
after `seconds` (default 60) or when stdin closes.
"""
from __future__ import annotations

import re
import sys
import threading

AGENT_PATH = "/org/mudos/bt_agent"
INTROSPECTION = """
<node>
  <interface name="org.bluez.Agent1">
    <method name="Release"/>
    <method name="RequestPinCode"><arg type="o" direction="in"/><arg type="s" direction="out"/></method>
    <method name="DisplayPinCode"><arg type="o" direction="in"/><arg type="s" direction="in"/></method>
    <method name="RequestPasskey"><arg type="o" direction="in"/><arg type="u" direction="out"/></method>
    <method name="DisplayPasskey"><arg type="o" direction="in"/><arg type="u" direction="in"/><arg type="q" direction="in"/></method>
    <method name="RequestConfirmation"><arg type="o" direction="in"/><arg type="u" direction="in"/></method>
    <method name="RequestAuthorization"><arg type="o" direction="in"/></method>
    <method name="AuthorizeService"><arg type="o" direction="in"/><arg type="s" direction="in"/></method>
    <method name="Cancel"/>
  </interface>
</node>
"""
ADDR_RE = re.compile(r"^([0-9A-F]{2}:){5}[0-9A-F]{2}$")


def device_path_matches(path: str, address: str) -> bool:
    """BlueZ device paths end in dev_AA_BB_CC_DD_EE_FF."""
    return path.rsplit("/", 1)[-1].upper() == "DEV_" + address.upper().replace(":", "_")


def main() -> int:
    if len(sys.argv) < 2 or not ADDR_RE.match(sys.argv[1].upper()):
        print("usage: bt_agent.py ADDRESS [seconds]", file=sys.stderr)
        return 2
    address = sys.argv[1].upper()
    seconds = int(sys.argv[2]) if len(sys.argv) > 2 else 60

    from gi.repository import Gio, GLib

    loop = GLib.MainLoop()
    bus = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
    rejected = "org.bluez.Error.Rejected"

    def on_call(_conn, _sender, _path, _iface, method, params, invocation):
        args = params.unpack()
        device = args[0] if args and isinstance(args[0], str) and args[0].startswith("/") else ""
        ours = bool(device) and device_path_matches(device, address)
        if method in ("Release", "Cancel", "DisplayPinCode", "DisplayPasskey"):
            invocation.return_value(None)
        elif not ours:
            print(f"refused {method} for {device or '?'}", flush=True)
            invocation.return_dbus_error(rejected, "Not the controller being paired")
        elif method == "RequestPinCode":
            invocation.return_value(GLib.Variant("(s)", ("0000",)))
        elif method == "RequestPasskey":
            invocation.return_value(GLib.Variant("(u)", (0,)))
        else:   # RequestConfirmation, RequestAuthorization, AuthorizeService
            print(f"accepted {method} for {address}", flush=True)
            invocation.return_value(None)

    node = Gio.DBusNodeInfo.new_for_xml(INTROSPECTION)
    reg = bus.register_object(AGENT_PATH, node.interfaces[0], on_call, None, None)

    def manager(method: str, args: GLib.Variant | None) -> None:
        bus.call_sync("org.bluez", "/org/bluez", "org.bluez.AgentManager1", method,
                      args, None, Gio.DBusCallFlags.NONE, 5000, None)

    manager("RegisterAgent", GLib.Variant("(os)", (AGENT_PATH, "NoInputNoOutput")))
    manager("RequestDefaultAgent", GLib.Variant("(o)", (AGENT_PATH,)))
    print(f"agent ready for {address}", flush=True)

    GLib.timeout_add_seconds(seconds, loop.quit)

    def watch_stdin() -> None:      # the daemon closing our stdin ends us too
        try:
            sys.stdin.read()
        except (OSError, ValueError):
            pass
        GLib.idle_add(loop.quit)
    threading.Thread(target=watch_stdin, daemon=True).start()

    try:
        loop.run()
    finally:
        try:
            manager("UnregisterAgent", GLib.Variant("(o)", (AGENT_PATH,)))
        except GLib.Error:
            pass
        bus.unregister_object(reg)
    return 0


if __name__ == "__main__":
    sys.exit(main())
