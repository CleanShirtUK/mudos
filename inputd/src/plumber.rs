//! InputPlumber over D-Bus, through busctl: what it manages and which virtual
//! devices each pad (a "composite device") gets. Calls are rare (start-up,
//! hot-plug, shutdown), so a process per call is fine.

use std::process::Command;

const SERVICE: &str = "org.shadowblip.InputPlumber";
const MANAGER: &str = "/org/shadowblip/InputPlumber/Manager";
const COMPOSITE: &str = "org.shadowblip.Input.CompositeDevice";

/// The targets a pad gets back when the engine lets it go: an ordinary
/// virtual pad, mouse and keyboard, as InputPlumber's own configs default to.
pub const RELEASED_TARGETS: &[&str] = &["xbox-elite", "mouse", "keyboard"];

fn busctl(args: &[&str]) -> Result<String, String> {
    let out = Command::new("busctl")
        .arg("--system")
        .args(args)
        .output()
        .map_err(|e| format!("busctl: {e}"))?;
    if out.status.success() {
        Ok(String::from_utf8_lossy(&out.stdout).into_owned())
    } else {
        // busctl prints introspection noise ("Unexpected signal <arg> direction")
        // on stderr even when a call works: only the last line is the error.
        let err = String::from_utf8_lossy(&out.stderr);
        Err(err.lines().rfind(|l| !l.contains("Unexpected signal")).unwrap_or("failed").to_owned())
    }
}

/// The D-Bus unique name currently owning InputPlumber, so a restart between
/// scan ticks is detected even when the well-known name is already back.
pub fn owner() -> Option<String> {
    let out = busctl(&[
        "--json=short",
        "call",
        "org.freedesktop.DBus",
        "/org/freedesktop/DBus",
        "org.freedesktop.DBus",
        "GetNameOwner",
        "s",
        SERVICE,
    ]).ok()?;
    parse_owner_json(&out)
}

pub fn manage_all_enabled() -> Option<bool> {
    let out = busctl(&[
        "--json=short",
        "get-property",
        SERVICE,
        MANAGER,
        "org.shadowblip.InputManager",
        "ManageAllDevices",
    ]).ok()?;
    parse_bool_json(&out)
}

fn parse_owner_json(out: &str) -> Option<String> {
    let v: serde_json::Value = serde_json::from_str(out.trim()).ok()?;
    v.get("data")?.as_array()?.first()?.as_str().filter(|s| !s.is_empty()).map(str::to_owned)
}

fn parse_bool_json(out: &str) -> Option<bool> {
    let v: serde_json::Value = serde_json::from_str(out.trim()).ok()?;
    v.get("data")?.as_bool()
}

pub fn manage_all(on: bool) -> Result<(), String> {
    busctl(&["set-property", SERVICE, MANAGER, "org.shadowblip.InputManager", "ManageAllDevices", "b",
             if on { "true" } else { "false" }])
        .map(|_| ())
}

/// The object paths of every composite device (one per physical pad).
pub fn composites() -> Vec<String> {
    let Ok(tree) = busctl(&["tree", "--list", SERVICE]) else { return Vec::new() };
    let mut paths: Vec<String> = tree
        .lines()
        .map(str::trim)
        .filter(|l| {
            l.rsplit('/').next().is_some_and(|last| {
                last.strip_prefix("CompositeDevice").is_some_and(|n| !n.is_empty() && n.bytes().all(|b| b.is_ascii_digit()))
            })
        })
        .map(str::to_owned)
        .collect();
    paths.sort();
    paths
}

fn property(path: &str, name: &str) -> Option<serde_json::Value> {
    let out = busctl(&["--json=short", "get-property", SERVICE, path, COMPOSITE, name]).ok()?;
    let v: serde_json::Value = serde_json::from_str(out.trim()).ok()?;
    v.get("data").cloned()
}

pub fn name(path: &str) -> String {
    property(path, "Name").and_then(|v| v.as_str().map(str::to_owned)).unwrap_or_else(|| "Controller".into())
}

/// The source device paths reported by InputPlumber, returning `None` when
/// the D-Bus call itself failed so transient errors don't drop live pads.
pub fn source_paths_opt(path: &str) -> Option<Vec<String>> {
    parse_source_paths(&property(path, "SourceDevicePaths")?)
}

fn parse_source_paths(v: &serde_json::Value) -> Option<Vec<String>> {
    let arr = v.as_array()?;
    Some(arr.iter().filter_map(|s| s.as_str().map(str::to_owned)).collect())
}

pub fn source_paths(path: &str) -> Vec<String> {
    source_paths_opt(path).unwrap_or_default()
}

/// The Bluetooth address of a pad, as its input node names it ("" when it is
/// wired or built in, or says something else there).
pub fn address(path: &str) -> String {
    source_paths(path)
        .iter()
        .filter_map(|s| s.rsplit('/').next())
        .filter_map(|node| {
            let class = if node.starts_with("hidraw") { "hidraw" } else { "input" };
            let text = |what: &str| std::fs::read_to_string(format!("/sys/class/{class}/{node}/device/{what}")).ok();
            text("uniq").or_else(|| text("uevent")?.lines().find_map(|l| l.strip_prefix("HID_UNIQ=").map(str::to_owned)))
        })
        .find_map(|v| mac(&v))
        .unwrap_or_default()
}

fn mac(text: &str) -> Option<String> {
    let t = text.trim();
    let parts: Vec<_> = t.split(':').collect();
    (parts.len() == 6 && parts.iter().all(|p| p.len() == 2 && p.bytes().all(|b| b.is_ascii_hexdigit())))
        .then(|| t.to_uppercase())
}

pub fn set_targets(path: &str, targets: &[&str]) -> Result<(), String> {
    let count = targets.len().to_string();
    let mut args = vec!["call", SERVICE, path, COMPOSITE, "SetTargetDevices", "as", count.as_str()];
    args.extend_from_slice(targets);
    busctl(&args).map(|_| ())
}

/// The USB vendor and product of a pad's first source device, for its
/// button style and the prompts games show.
pub fn ids(path: &str) -> Option<(u16, u16)> {
    for source in source_paths(path) {
        let node = source.rsplit('/').next()?.to_owned();
        let class = if node.starts_with("hidraw") { "hidraw" } else { "input" };
        let uevent = std::fs::read_to_string(format!("/sys/class/{class}/{node}/device/uevent")).ok();
        let id = uevent.as_deref().and_then(|t| t.lines().find_map(|l| l.strip_prefix("HID_ID=").map(str::to_owned)));
        if let Some(id) = id {
            // HID_ID=0003:0000054C:00000CE6
            let mut parts = id.split(':').skip(1).map(|v| u32::from_str_radix(v, 16).ok());
            if let (Some(Some(v)), Some(Some(p))) = (parts.next(), parts.next()) {
                return Some((v as u16, p as u16));
            }
        }
        let read = |what: &str| std::fs::read_to_string(format!("/sys/class/{class}/{node}/device/id/{what}")).ok()
            .and_then(|v| u16::from_str_radix(v.trim(), 16).ok());
        if let (Some(v), Some(p)) = (read("vendor"), read("product")) {
            return Some((v, p));
        }
    }
    None
}

/// What SDL should call a pad of this kind (SDL_GAMECONTROLLERTYPE), so a
/// game shows its buttons: none for an Xbox-style pad, which the game's pad is.
pub fn sdl_type((vendor, product): (u16, u16)) -> Option<&'static str> {
    match (vendor, product) {
        (0x054c, 0x0ce6 | 0x0df2) => Some("PS5"),
        (0x054c, _) => Some("PS4"),
        (0x057e, _) => Some("SwitchPro"),
        _ => None,
    }
}

/// The shell's button style for a vendor.
pub fn style(vendor: Option<u16>) -> &'static str {
    match vendor {
        Some(0x054c) => "playstation",
        Some(0x057e) => "nintendo",
        _ => "xbox",
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn bluetooth_addresses() {
        assert_eq!(mac("aa:bb:cc:01:02:03\n").as_deref(), Some("AA:BB:CC:01:02:03"));
        assert_eq!(mac(""), None);
        assert_eq!(mac("NEPTUNE-SERIAL"), None);
    }

    #[test]
    fn styles_by_vendor() {
        assert_eq!(style(Some(0x054c)), "playstation");
        assert_eq!(style(Some(0x057e)), "nintendo");
        assert_eq!(style(Some(0x28de)), "xbox");
        assert_eq!(style(None), "xbox");
        assert_eq!(sdl_type((0x054c, 0x0ce6)), Some("PS5"));
        assert_eq!(sdl_type((0x054c, 0x09cc)), Some("PS4"));
        assert_eq!(sdl_type((0x28de, 0x1205)), None);
    }

    #[test]
    fn parses_dbus_owner_and_manage_all() {
        assert_eq!(parse_owner_json(r#"{"type":"s","data":[":1.42"]}"#).as_deref(), Some(":1.42"));
        assert_eq!(parse_owner_json(r#"{"type":"s","data":[""]}"#), None);
        assert_eq!(parse_owner_json("not json"), None);
        assert_eq!(parse_bool_json(r#"{"type":"b","data":true}"#), Some(true));
        assert_eq!(parse_bool_json(r#"{"type":"b","data":false}"#), Some(false));
        assert_eq!(parse_bool_json(r#"{"type":"s","data":"true"}"#), None);
        assert_eq!(parse_source_paths(&serde_json::json!([])), Some(vec![]));
        assert_eq!(
            parse_source_paths(&serde_json::json!(["/dev/input/event8"])),
            Some(vec!["/dev/input/event8".to_owned()])
        );
        assert_eq!(parse_source_paths(&serde_json::json!("bad")), None);
    }
}
