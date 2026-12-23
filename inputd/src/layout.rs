//! Layouts: what each physical input does in a game (docs/input-engine.md).
//!
//! A layout arrives from the shell as JSON (the `layout` of the game's
//! controller profile, kept by the daemon). Anything it leaves out plays as
//! the pad itself: buttons, sticks and triggers to the same ones on the
//! game's pad, back paddles and trackpads to nothing, gyro off.
//!
//! ```json
//! {
//!   "buttons": {"l4": "pad:a", "r4": ["key:Shift_L"], "lb+a": "key:q",
//!               "y": {"press": "pad:y", "long": "key:Tab", "longMs": 400},
//!               "r5": {"press": "mouse:1", "turbo": 80}, "l5": "layer:alt"},
//!   "leftStick": {"mode": "joystick" | "dpad" | "wasd" | "arrows" | "mouse" | "scroll" | "flick" | "none", ...},
//!   "rightStick": {...},
//!   "leftTrigger": {"mode": "trigger" | "button" | "none", "soft": "...", "full": "..."},
//!   "leftPad": {"mode": "none" | "mouse" | "scroll" | "joystick" | "dpad" | "buttons", ...},
//!   "rightPad": {...}, "centerPad": {...},
//!   "gyro": {"mode": "off" | "mouse" | "joystick", "enable": "always" | "touch:r3" | "hold:l5" | "toggle:r4" | "off:l5", ...},
//!   "layers": {"alt": {"buttons": {...}, "rightPad": {...}, ...}},
//!   "sets": {"driving": {...a whole layout: in place of the base while it is the set...}}
//! }
//! ```
//!
//! Outputs: `pad:<a|b|x|y|lb|rb|lt|rt|l3|r3|start|select|up|down|left|right>`,
//! `key:<X keysym name>` (several with `+`), `mouse:<1 left|2 middle|3 right|4
//! wheel up|5 wheel down|8 back|9 forward>`, `layer:<name>` (while held),
//! `toggle:<name>`, `on:<name>` / `off:<name>` (a layer on or off),
//! `set:<name>` (the action set; `set:` the base), `none`.
//!
//! A button's `tap` plays its outputs briefly as it goes down (Steam's start
//! press). Trackpads and sticks can be menus (`{"mode": "menu", "kind":
//! "grid" | "radial", "outputs": [...], "labels": [...], "fire": "click" |
//! "release"}`): the shell draws them while they are open (`menu` events).

use std::collections::{HashMap, HashSet};
use std::time::{Duration, Instant};

use serde_json::Value;

use crate::engine::GamePad;
use crate::ucis::{Button, State, Touch};

// --- outputs ---------------------------------------------------------------

/// Buttons of the game's pad, by their index in `GamePad::buttons`, then the
/// D-pad and the triggers pulled all the way.
#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash)]
pub enum PadOut {
    Button(usize),
    Up,
    Down,
    Left,
    Right,
    LeftTrigger,
    RightTrigger,
    /// A stick pushed all the way: the axis (0 left x, 1 left y, 2 right x,
    /// 3 right y) and its direction (-1 up or left, 1 down or right).
    Stick(usize, i8),
}

#[derive(Clone, Debug, PartialEq, Eq, Hash)]
pub enum Output {
    Pad(PadOut),
    Key(u16),
    Mouse(u8),
    Layer(String),
    Toggle(String),
    On(String),
    Off(String),
    /// The action set ("" the base).
    Set(String),
}

fn pad_out(name: &str) -> Option<PadOut> {
    Some(match name {
        "a" | "south" => PadOut::Button(0),
        "b" | "east" => PadOut::Button(1),
        "y" | "north" => PadOut::Button(2),
        "x" | "west" => PadOut::Button(3),
        "lb" => PadOut::Button(4),
        "rb" => PadOut::Button(5),
        "select" | "back" => PadOut::Button(6),
        "start" => PadOut::Button(7),
        "l3" => PadOut::Button(8),
        "r3" => PadOut::Button(9),
        "up" => PadOut::Up,
        "down" => PadOut::Down,
        "left" => PadOut::Left,
        "right" => PadOut::Right,
        "lt" => PadOut::LeftTrigger,
        "rt" => PadOut::RightTrigger,
        "ls_up" => PadOut::Stick(1, -1),
        "ls_down" => PadOut::Stick(1, 1),
        "ls_left" => PadOut::Stick(0, -1),
        "ls_right" => PadOut::Stick(0, 1),
        "rs_up" => PadOut::Stick(3, -1),
        "rs_down" => PadOut::Stick(3, 1),
        "rs_left" => PadOut::Stick(2, -1),
        "rs_right" => PadOut::Stick(2, 1),
        _ => return None,
    })
}

/// One output string ("key:Control_L+c" is two).
pub fn parse_outputs(text: &str) -> Vec<Output> {
    let Some((kind, rest)) = text.split_once(':') else { return Vec::new() };
    match kind {
        "pad" => pad_out(rest).map(Output::Pad).into_iter().collect(),
        "key" => rest.split('+').filter_map(keycode).map(Output::Key).collect(),
        "mouse" => match rest.parse::<u8>() {
            Ok(n @ (1..=5 | 8 | 9)) => vec![Output::Mouse(n)],
            _ => Vec::new(),
        },
        "layer" if !rest.is_empty() => vec![Output::Layer(rest.to_owned())],
        "toggle" if !rest.is_empty() => vec![Output::Toggle(rest.to_owned())],
        "on" if !rest.is_empty() => vec![Output::On(rest.to_owned())],
        "off" if !rest.is_empty() => vec![Output::Off(rest.to_owned())],
        "set" => vec![Output::Set(rest.to_owned())],
        _ => Vec::new(),
    }
}

fn outputs_of(v: Option<&Value>) -> Vec<Output> {
    match v {
        Some(Value::String(s)) => parse_outputs(s),
        Some(Value::Array(a)) => a.iter().filter_map(Value::as_str).flat_map(parse_outputs).collect(),
        _ => Vec::new(),
    }
}

/// An X keysym name (the names the shell's profiles use) as an evdev key code.
pub fn keycode(name: &str) -> Option<u16> {
    const LETTERS: [u16; 26] = [30, 48, 46, 32, 18, 33, 34, 35, 23, 36, 37, 38, 50, 49, 24, 25, 16, 19, 31, 20, 22, 47, 17, 45, 21, 44];
    const DIGITS: [u16; 10] = [11, 2, 3, 4, 5, 6, 7, 8, 9, 10];
    const KEYPAD: [u16; 10] = [82, 79, 80, 81, 75, 76, 77, 71, 72, 73];
    let b = name.as_bytes();
    if b.len() == 1 {
        let c = b[0].to_ascii_lowercase();
        if c.is_ascii_lowercase() {
            return Some(LETTERS[(c - b'a') as usize]);
        }
        if c.is_ascii_digit() {
            return Some(DIGITS[(c - b'0') as usize]);
        }
    }
    if let Some(n) = name.strip_prefix("KP_").and_then(|d| d.parse::<usize>().ok()) {
        return KEYPAD.get(n).copied();
    }
    if let Some(n) = name.strip_prefix('F').and_then(|d| d.parse::<u16>().ok()) {
        return match n {
            1..=10 => Some(58 + n),
            11 => Some(87),
            12 => Some(88),
            13..=24 => Some(183 + n - 13),
            _ => None,
        };
    }
    Some(match name {
        "space" => 57, "Return" => 28, "Escape" => 1, "Tab" => 15, "BackSpace" => 14,
        "Delete" => 111, "Insert" => 110, "Home" => 102, "End" => 107,
        "Prior" | "Page_Up" => 104, "Next" | "Page_Down" => 109, "Caps_Lock" => 58,
        "Shift_L" => 42, "Shift_R" => 54, "Control_L" => 29, "Control_R" => 97,
        "Alt_L" => 56, "Alt_R" => 100, "Super_L" => 125,
        "Up" => 103, "Down" => 108, "Left" => 105, "Right" => 106,
        "minus" => 12, "equal" => 13, "bracketleft" => 26, "bracketright" => 27,
        "semicolon" => 39, "apostrophe" => 40, "grave" => 41, "backslash" => 43,
        "comma" => 51, "period" => 52, "slash" => 53,
        _ => return None,
    })
}

// --- the layout ------------------------------------------------------------

#[derive(Clone, Debug, Default, PartialEq)]
pub struct Activators {
    pub press: Vec<Output>,
    pub long: Vec<Output>,
    pub long_ms: u64,
    pub double: Vec<Output>,
    pub release: Vec<Output>,
    pub tap: Vec<Output>,
    pub turbo_ms: u64,
}

impl Activators {
    fn parse(v: &Value) -> Activators {
        match v {
            Value::Object(o) => Activators {
                press: outputs_of(o.get("press")),
                long: outputs_of(o.get("long")),
                long_ms: o.get("longMs").and_then(Value::as_u64).unwrap_or(400).clamp(100, 3000),
                double: outputs_of(o.get("double")),
                release: outputs_of(o.get("release")),
                tap: outputs_of(o.get("tap")),
                turbo_ms: o.get("turbo").and_then(Value::as_u64).map(|t| t.clamp(30, 1000)).unwrap_or(0),
            },
            other => Activators { press: outputs_of(Some(other)), long_ms: 400, ..Default::default() },
        }
    }
    fn simple(outputs: Vec<Output>) -> Activators {
        Activators { press: outputs, long_ms: 400, ..Default::default() }
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Side {
    Left,
    Right,
}

#[derive(Clone, Debug, PartialEq)]
pub enum StickMode {
    None,
    Joystick { target: Side, deadzone: f32, invert_y: bool },
    Dpad { outputs: [Vec<Output>; 4] },
    Mouse { speed: f32 },
    Scroll { speed: f32 },
    Flick { turn: f32 },
    Menu(Menu),
}

/// A touch or radial menu: what each of its items sends, and what the shell
/// shows for them.
#[derive(Clone, Debug, PartialEq)]
pub struct Menu {
    pub radial: bool,
    pub rows: usize,
    pub cols: usize,
    pub outputs: Vec<Vec<Output>>,
    pub labels: Vec<String>,
    /// Fires as the finger lifts (or the stick returns), not only on a click.
    pub on_release: bool,
}

impl Menu {
    fn parse(o: &serde_json::Map<String, Value>) -> Option<Menu> {
        let outputs: Vec<Vec<Output>> = o.get("outputs").and_then(Value::as_array)?
            .iter().take(16).map(|v| outputs_of(Some(v))).collect();
        if outputs.is_empty() {
            return None;
        }
        let radial = o.get("kind").and_then(Value::as_str) == Some("radial");
        let n = outputs.len();
        let cols = o.get("cols").and_then(Value::as_u64).map(|c| c.clamp(1, 4) as usize)
            .unwrap_or_else(|| (n as f32).sqrt().ceil() as usize);
        let rows = n.div_ceil(cols);
        let labels = o.get("labels").and_then(Value::as_array)
            .map(|a| a.iter().take(n).map(|v| v.as_str().unwrap_or("").chars().take(40).collect()).collect())
            .unwrap_or_default();
        Some(Menu { radial, rows, cols, outputs, labels, on_release: o.get("fire").and_then(Value::as_str) == Some("release") })
    }

    /// The item at a point (-1..1 from the centre, down and right positive).
    fn at(&self, x: f32, y: f32, inner: f32) -> Option<usize> {
        let n = self.outputs.len();
        if self.radial {
            if (x * x + y * y).sqrt() < inner {
                return None;
            }
            let angle = (x.atan2(-y).to_degrees() + 360.0) % 360.0;   // 0 up, clockwise
            let sector = 360.0 / n as f32;
            return Some(((angle + sector / 2.0) / sector) as usize % n);
        }
        let r = (((y + 1.0) / 2.0 * self.rows as f32) as usize).min(self.rows - 1);
        let c = (((x + 1.0) / 2.0 * self.cols as f32) as usize).min(self.cols - 1);
        let i = r * self.cols + c;
        (i < n).then_some(i)
    }

    fn event(&self, source: &str, open: bool, at: Option<usize>) -> Value {
        serde_json::json!({
            "t": "menu", "source": source, "open": open, "kind": if self.radial { "radial" } else { "grid" },
            "rows": self.rows, "cols": self.cols, "count": self.outputs.len(), "labels": self.labels, "at": at,
        })
    }
}

#[derive(Clone, Debug, PartialEq)]
pub enum TriggerMode {
    None,
    /// Analog to the game's trigger; a full pull can also send `full`.
    Trigger { target: Side, deadzone: f32, full: Vec<Output> },
    Button { soft: Vec<Output>, full: Vec<Output>, threshold: f32 },
}

#[derive(Clone, Debug, PartialEq)]
pub enum PadMode {
    None,
    Mouse { speed: f32 },
    Scroll { step: f32, haptics: bool },
    Joystick { target: Side, deadzone: f32 },
    /// A grid of regions (the D-pad is 3 x 3 with the corners and centre
    /// empty), each pressed on touch or only on click.
    Regions { rows: usize, cols: usize, outputs: Vec<Vec<Output>>, on_click: bool, haptics: bool },
    /// One button: these outputs while touched (its click is the pad's click).
    Button { touch: Vec<Output> },
    Menu(Menu),
}

#[derive(Clone, Debug, PartialEq)]
pub enum GyroEnable {
    Always,
    WhileHeld(Button),
    UnlessHeld(Button),
    Toggle(Button),
    WhileTouching(Touched),
}

#[derive(Clone, Copy, Debug, PartialEq)]
pub enum Touched {
    LeftPad,
    RightPad,
    CenterPad,
    LeftStick,
    RightStick,
}

#[derive(Clone, Debug, PartialEq)]
pub enum GyroMode {
    Off,
    /// Mouse pixels per degree turned.
    Mouse { sensitivity: f32 },
    /// Stick deflection: full at `full_dps` degrees per second.
    Joystick { target: Side, full_dps: f32 },
}

#[derive(Clone, Debug, PartialEq)]
pub struct Gyro {
    pub mode: GyroMode,
    pub enable: GyroEnable,
    pub invert_x: bool,
    pub invert_y: bool,
    /// Yaw from the roll axis instead (a pad held flat, steered like a wheel).
    pub roll_as_yaw: bool,
}

/// What a layer (or the base) sets; a layer sets only what it names.
#[derive(Clone, Debug, Default, PartialEq)]
pub struct Bindings {
    pub buttons: HashMap<Button, Activators>,
    pub chords: Vec<(Button, Button, Activators)>,
    pub left_stick: Option<StickMode>,
    pub right_stick: Option<StickMode>,
    pub left_trigger: Option<TriggerMode>,
    pub right_trigger: Option<TriggerMode>,
    pub left_pad: Option<PadMode>,
    pub right_pad: Option<PadMode>,
    pub center_pad: Option<PadMode>,
    pub gyro: Option<Gyro>,
}

#[derive(Clone, Debug, Default, PartialEq)]
pub struct Layout {
    pub base: Bindings,
    pub layers: HashMap<String, Bindings>,
    pub sets: HashMap<String, Bindings>,
}

/// A layout's button name as the physical button (Xbox positions: "a" is
/// the bottom face button on every pad).
pub fn button(name: &str) -> Option<Button> {
    Some(match name {
        "a" | "south" => Button::South,
        "b" | "east" => Button::East,
        "x" | "west" => Button::West,
        "y" | "north" => Button::North,
        "lt" | "lt_click" => Button::LeftTrigger,
        "rt" | "rt_click" => Button::RightTrigger,
        other => return Button::ALL.into_iter().find(|b| b.name() == other),
    })
}

fn side(v: Option<&Value>, default: Side) -> Side {
    match v.and_then(Value::as_str) {
        Some("left") => Side::Left,
        Some("right") => Side::Right,
        _ => default,
    }
}

fn num(o: &serde_json::Map<String, Value>, key: &str, default: f32, min: f32, max: f32) -> f32 {
    o.get(key).and_then(Value::as_f64).map(|v| v as f32).unwrap_or(default).clamp(min, max)
}

fn stick_mode(v: &Value, own: Side) -> Option<StickMode> {
    let o = v.as_object()?;
    let keys = |names: [&str; 4]| names.map(|n| parse_outputs(&format!("key:{n}")));
    Some(match o.get("mode").and_then(Value::as_str)? {
        "none" => StickMode::None,
        "joystick" => StickMode::Joystick {
            target: side(o.get("target"), own),
            deadzone: num(o, "deadzone", 0.08, 0.0, 0.9),
            invert_y: o.get("invertY").and_then(Value::as_bool).unwrap_or(false),
        },
        "dpad" => StickMode::Dpad {
            outputs: ["up", "down", "left", "right"].map(|d| {
                let out = outputs_of(o.get(d));
                if out.is_empty() && !o.contains_key(d) { parse_outputs(&format!("pad:{d}")) } else { out }
            }),
        },
        "wasd" => StickMode::Dpad { outputs: keys(["w", "s", "a", "d"]) },
        "arrows" => StickMode::Dpad { outputs: keys(["Up", "Down", "Left", "Right"]) },
        "mouse" => StickMode::Mouse { speed: num(o, "speed", 1200.0, 50.0, 10000.0) },
        "scroll" => StickMode::Scroll { speed: num(o, "speed", 14.0, 1.0, 100.0) },
        "flick" => StickMode::Flick { turn: num(o, "turn", 3600.0, 100.0, 100000.0) },
        "menu" => StickMode::Menu(Menu::parse(o)?),
        _ => return None,
    })
}

fn trigger_mode(v: &Value, own: Side) -> Option<TriggerMode> {
    let o = v.as_object()?;
    Some(match o.get("mode").and_then(Value::as_str)? {
        "none" => TriggerMode::None,
        "trigger" => TriggerMode::Trigger {
            target: side(o.get("target"), own),
            deadzone: num(o, "deadzone", 0.0, 0.0, 0.9),
            full: outputs_of(o.get("full")),
        },
        "button" => TriggerMode::Button {
            soft: outputs_of(o.get("soft")),
            full: outputs_of(o.get("full")),
            threshold: num(o, "threshold", 0.5, 0.05, 0.95),
        },
        _ => return None,
    })
}

fn pad_mode(v: &Value) -> Option<PadMode> {
    let o = v.as_object()?;
    Some(match o.get("mode").and_then(Value::as_str)? {
        "none" => PadMode::None,
        "mouse" => PadMode::Mouse { speed: num(o, "speed", 1600.0, 50.0, 20000.0) },
        "scroll" => PadMode::Scroll {
            step: num(o, "step", 0.08, 0.01, 0.5),
            haptics: o.get("haptics").and_then(Value::as_bool).unwrap_or(true),
        },
        "joystick" => PadMode::Joystick { target: side(o.get("target"), Side::Right), deadzone: num(o, "deadzone", 0.1, 0.0, 0.9) },
        "dpad" => {
            let d = |k: &str, default: &str| {
                let out = outputs_of(o.get(k));
                if out.is_empty() && !o.contains_key(k) { parse_outputs(default) } else { out }
            };
            PadMode::Regions {
                rows: 3,
                cols: 3,
                outputs: vec![
                    vec![], d("up", "pad:up"), vec![],
                    d("left", "pad:left"), vec![], d("right", "pad:right"),
                    vec![], d("down", "pad:down"), vec![],
                ],
                on_click: o.get("on").and_then(Value::as_str) != Some("touch"),
                haptics: o.get("haptics").and_then(Value::as_bool).unwrap_or(true),
            }
        }
        "buttons" => {
            let rows = o.get("rows").and_then(Value::as_u64).unwrap_or(2).clamp(1, 4) as usize;
            let cols = o.get("cols").and_then(Value::as_u64).unwrap_or(2).clamp(1, 4) as usize;
            let list: Vec<Vec<Output>> = o.get("outputs").and_then(Value::as_array)
                .map(|a| a.iter().map(|v| outputs_of(Some(v))).collect())
                .unwrap_or_default();
            let mut outputs = vec![Vec::new(); rows * cols];
            for (i, out) in list.into_iter().take(rows * cols).enumerate() {
                outputs[i] = out;
            }
            PadMode::Regions {
                rows,
                cols,
                outputs,
                on_click: o.get("on").and_then(Value::as_str) == Some("click"),
                haptics: o.get("haptics").and_then(Value::as_bool).unwrap_or(true),
            }
        }
        "button" => PadMode::Button { touch: outputs_of(o.get("touch")) },
        "menu" => PadMode::Menu(Menu::parse(o)?),
        _ => return None,
    })
}

fn gyro(v: &Value) -> Option<Gyro> {
    let o = v.as_object()?;
    let mode = match o.get("mode").and_then(Value::as_str)? {
        "off" => GyroMode::Off,
        "mouse" => GyroMode::Mouse { sensitivity: num(o, "sensitivity", 16.0, 0.5, 200.0) },
        "joystick" => GyroMode::Joystick { target: side(o.get("target"), Side::Right), full_dps: num(o, "fullDps", 240.0, 20.0, 2000.0) },
        _ => return None,
    };
    let enable = match o.get("enable").and_then(Value::as_str).unwrap_or("always") {
        "always" => GyroEnable::Always,
        e => {
            let (kind, what) = e.split_once(':')?;
            match kind {
                "touch" => GyroEnable::WhileTouching(match what {
                    "lpad" => Touched::LeftPad,
                    "rpad" => Touched::RightPad,
                    "cpad" => Touched::CenterPad,
                    "l3" => Touched::LeftStick,
                    "r3" => Touched::RightStick,
                    _ => return None,
                }),
                "hold" => GyroEnable::WhileHeld(button(what)?),
                "off" => GyroEnable::UnlessHeld(button(what)?),
                "toggle" => GyroEnable::Toggle(button(what)?),
                _ => return None,
            }
        }
    };
    Some(Gyro {
        mode,
        enable,
        invert_x: o.get("invertX").and_then(Value::as_bool).unwrap_or(false),
        invert_y: o.get("invertY").and_then(Value::as_bool).unwrap_or(false),
        roll_as_yaw: o.get("yaw").and_then(Value::as_str) == Some("roll"),
    })
}

impl Bindings {
    fn parse(v: &Value) -> Bindings {
        let mut b = Bindings::default();
        let Some(o) = v.as_object() else { return b };
        if let Some(buttons) = o.get("buttons").and_then(Value::as_object) {
            for (name, act) in buttons {
                if let Some((m, k)) = name.split_once('+') {
                    if let (Some(m), Some(k)) = (button(m), button(k)) {
                        b.chords.push((m, k, Activators::parse(act)));
                    }
                } else if let Some(btn) = button(name) {
                    // The Guide and Quick Access buttons are the shell's.
                    if !matches!(btn, Button::Guide | Button::Quick | Button::Quick2) {
                        b.buttons.insert(btn, Activators::parse(act));
                    }
                }
            }
        }
        b.left_stick = o.get("leftStick").and_then(|v| stick_mode(v, Side::Left));
        b.right_stick = o.get("rightStick").and_then(|v| stick_mode(v, Side::Right));
        b.left_trigger = o.get("leftTrigger").and_then(|v| trigger_mode(v, Side::Left));
        b.right_trigger = o.get("rightTrigger").and_then(|v| trigger_mode(v, Side::Right));
        b.left_pad = o.get("leftPad").and_then(pad_mode);
        b.right_pad = o.get("rightPad").and_then(pad_mode);
        b.center_pad = o.get("centerPad").and_then(pad_mode);
        b.gyro = o.get("gyro").and_then(gyro);
        b
    }
}

impl Layout {
    pub fn parse(v: &Value) -> Layout {
        let mut layout = Layout { base: Bindings::parse(v), layers: HashMap::new(), sets: HashMap::new() };
        if let Some(sets) = v.get("sets").and_then(Value::as_object) {
            for (name, l) in sets.iter().take(16) {
                layout.sets.insert(name.clone(), Bindings::parse(l));
            }
        }
        if let Some(layers) = v.get("layers").and_then(Value::as_object) {
            for (name, l) in layers.iter().take(16) {
                layout.layers.insert(name.clone(), Bindings::parse(l));
            }
        }
        layout
    }
}

/// What each physical button does with no layout: the same button on the
/// game's pad. Back paddles, stick touch and trackpad clicks do nothing.
fn default_button(b: Button) -> Vec<Output> {
    let name = match b {
        Button::South => "a", Button::East => "b", Button::West => "x", Button::North => "y",
        Button::LeftBumper => "lb", Button::RightBumper => "rb",
        Button::Select => "select", Button::Start => "start",
        Button::LeftStick => "l3", Button::RightStick => "r3",
        Button::DpadUp => "up", Button::DpadDown => "down", Button::DpadLeft => "left", Button::DpadRight => "right",
        _ => return Vec::new(),
    };
    parse_outputs(&format!("pad:{name}"))
}

// --- playing it --------------------------------------------------------------

/// The devices' state a layout asks for, for one frame.
#[derive(Clone, Debug, Default, PartialEq)]
pub struct Frame {
    pub pad: GamePad,
    pub keys: HashSet<u16>,
    /// Bit n-1 for mouse button n (1 left, 2 middle, 3 right, 8 back, 9 forward).
    pub mouse_buttons: u16,
    pub mouse: (i32, i32),
    pub wheel: i32,
    /// Trackpad haptic pulses: (side 0 right / 1 left / 2 both, microseconds).
    pub haptics: Vec<(u8, u16)>,
}

#[derive(Default)]
struct Press {
    since: Option<Instant>,
    last_release: Option<Instant>,
    long_fired: bool,
    double: bool,
}

#[derive(Default)]
struct PadTrack {
    last: Option<(f32, f32)>,
    scroll: f32,
    region: Option<usize>,
    /// A menu's: open, its item, the click as it was.
    menu: Option<Option<usize>>,
    clicked: bool,
}

#[derive(Default)]
struct GyroTrack {
    fast: [f32; 3],
    bias: [f32; 3],
    settled: u32,
    toggled: bool,
    toggle_was: bool,
}

#[derive(Default)]
struct FlickTrack {
    out: bool,
    angle: f32,
    remaining: f32,
    rate: f32,
}

/// One pad's layout and what playing it remembers between frames.
pub struct Player {
    pub layout: Layout,
    presses: HashMap<Button, Press>,
    pulses: Vec<(Vec<Output>, Instant)>,
    toggled: Vec<String>,
    held_layers: Vec<String>,
    /// The action set ("" the base).
    set: String,
    pads: [PadTrack; 3],
    sticks: [PadTrack; 2],
    /// Menus opened, moved or closed: for the shell, which draws them.
    pub menu_events: Vec<Value>,
    gyro: GyroTrack,
    flick: [FlickTrack; 2],
    mouse_acc: (f32, f32),
    wheel_acc: f32,
    last: Option<Instant>,
    last_buttons: u64,
}

/// Raw gyro units per degree per second (InputPlumber passes the IMU's
/// ±2000 °/s range over an i16).
const GYRO_LSB_PER_DPS: f32 = 16.384;
const TAP: Duration = Duration::from_millis(40);
const DOUBLE: Duration = Duration::from_millis(250);

fn bit(b: Button) -> u64 {
    1u64 << b as u8
}

impl Player {
    pub fn new(layout: Layout) -> Player {
        Player {
            layout,
            presses: HashMap::new(),
            pulses: Vec::new(),
            toggled: Vec::new(),
            held_layers: Vec::new(),
            set: String::new(),
            pads: Default::default(),
            sticks: Default::default(),
            menu_events: Vec::new(),
            gyro: GyroTrack::default(),
            flick: Default::default(),
            mouse_acc: (0.0, 0.0),
            wheel_acc: 0.0,
            last: None,
            last_buttons: 0,
        }
    }

    pub fn set_layout(&mut self, layout: Layout) {
        *self = Player::new(layout);
    }

    /// Forget what is held (the game lost the pad): the next frame starts clean.
    pub fn reset(&mut self) {
        let layout = std::mem::take(&mut self.layout);
        *self = Player::new(layout);
    }

    /// The active layers, topmost last.
    fn layers(&self) -> Vec<&Bindings> {
        let mut out = vec![self.layout.sets.get(&self.set).unwrap_or(&self.layout.base)];
        for name in self.toggled.iter().chain(self.held_layers.iter()) {
            if let Some(l) = self.layout.layers.get(name) {
                out.push(l);
            }
        }
        out
    }

    fn pick<T: Clone>(&self, f: impl Fn(&Bindings) -> Option<T>) -> Option<T> {
        self.layers().into_iter().rev().find_map(f)
    }

    fn activators(&self, b: Button, s: &State) -> Option<Activators> {
        for l in self.layers().into_iter().rev() {
            if let Some((_, _, a)) = l.chords.iter().find(|(m, k, _)| *k == b && s.pressed(*m)) {
                return Some(a.clone());
            }
            if let Some(a) = l.buttons.get(&b) {
                return Some(a.clone());
            }
        }
        let d = default_button(b);
        (!d.is_empty()).then(|| Activators::simple(d))
    }

    /// The frame for this state. `s` has the shell's buttons and any held
    /// over from the shell already taken out.
    pub fn frame(&mut self, s: &State, now: Instant) -> Frame {
        let dt = self.last.map(|t| now.duration_since(t).as_secs_f32()).unwrap_or(0.0).min(0.05);
        self.last = Some(now);
        let mut f = Frame::default();
        let mut outs: Vec<Output> = Vec::new();

        // Buttons, through their activators.
        let changed = s.buttons ^ self.last_buttons;
        self.last_buttons = s.buttons;
        let mut new_layers: Vec<String> = Vec::new();
        let mut edges: Vec<Output> = Vec::new();   // layers and sets, changed as a button goes down or up
        for b in Button::ALL {
            let down = s.pressed(b);
            let Some(act) = self.activators(b, s) else { continue };
            let press = self.presses.entry(b).or_default();
            if changed & bit(b) != 0 {
                if down {
                    press.double = !act.double.is_empty()
                        && press.last_release.is_some_and(|r| now.duration_since(r) < DOUBLE);
                    press.since = Some(now);
                    press.long_fired = false;
                    edges.extend(act.press.iter().chain(act.tap.iter()).cloned());
                    if press.double {
                        edges.extend(act.double.iter().cloned());
                    }
                    if !act.tap.is_empty() {
                        self.pulses.push((act.tap.clone(), now + TAP));
                    }
                } else {
                    let held = press.since.map(|t| now.duration_since(t)).unwrap_or_default();
                    // A long-press binding's short press is a tap of its press outputs.
                    if !act.long.is_empty() && !press.long_fired && held < Duration::from_millis(act.long_ms) {
                        self.pulses.push((act.press.clone(), now + TAP));
                    }
                    if !act.release.is_empty() {
                        self.pulses.push((act.release.clone(), now + TAP));
                        edges.extend(act.release.iter().cloned());
                    }
                    press.since = None;
                    press.last_release = Some(now);
                }
            }
            if !down {
                continue;
            }
            let held = press.since.map(|t| now.duration_since(t)).unwrap_or_default();
            if press.double {
                outs.extend(act.double.iter().cloned());
            } else if !act.long.is_empty() {
                if held >= Duration::from_millis(act.long_ms) {
                    press.long_fired = true;
                    outs.extend(act.long.iter().cloned());
                }
            } else if act.turbo_ms > 0 {
                let period = act.turbo_ms as u128;
                if held.as_millis() % period < period / 2 {
                    outs.extend(act.press.iter().cloned());
                }
            } else {
                outs.extend(act.press.iter().cloned());
            }
        }
        for o in edges {
            match o {
                Output::Toggle(name) => {
                    if let Some(i) = self.toggled.iter().position(|t| *t == name) {
                        self.toggled.remove(i);
                    } else {
                        self.toggled.push(name);
                    }
                }
                Output::On(name) => {
                    if !self.toggled.contains(&name) {
                        self.toggled.push(name);
                    }
                }
                Output::Off(name) => self.toggled.retain(|t| *t != name),
                // A set's layers are its own: they go with it.
                Output::Set(name) => {
                    if name != self.set {
                        self.set = name;
                        self.toggled.clear();
                    }
                }
                _ => {}
            }
        }
        self.pulses.retain(|(_, until)| *until > now);
        for (o, _) in &self.pulses {
            outs.extend(o.iter().cloned());
        }
        for o in &outs {
            if let Output::Layer(name) = o {
                new_layers.push(name.clone());
            }
        }
        self.held_layers = new_layers;

        // Sticks.
        let mut sticks = [0f32; 4];
        let ls = self.pick(|l| l.left_stick.clone()).unwrap_or(StickMode::Joystick { target: Side::Left, deadzone: 0.0, invert_y: false });
        let rs = self.pick(|l| l.right_stick.clone()).unwrap_or(StickMode::Joystick { target: Side::Right, deadzone: 0.0, invert_y: false });
        self.stick(&ls, s.left_stick, 0, dt, &mut sticks, &mut outs);
        self.stick(&rs, s.right_stick, 1, dt, &mut sticks, &mut outs);
        for (which, mode, xy, click) in [(0, &ls, s.left_stick, s.pressed(Button::LeftStick)), (1, &rs, s.right_stick, s.pressed(Button::RightStick))] {
            let menu = if let StickMode::Menu(m) = mode { Some(m) } else { None };
            self.stick_menu(which, menu, xy, click, now, &mut outs);
        }

        // Triggers.
        let mut triggers = [0f32; 2];
        let lt = self.pick(|l| l.left_trigger.clone()).unwrap_or(TriggerMode::Trigger { target: Side::Left, deadzone: 0.0, full: Vec::new() });
        let rt = self.pick(|l| l.right_trigger.clone()).unwrap_or(TriggerMode::Trigger { target: Side::Right, deadzone: 0.0, full: Vec::new() });
        for (mode, v) in [(lt, s.left_trigger), (rt, s.right_trigger)] {
            match mode {
                TriggerMode::None => {}
                TriggerMode::Trigger { target, deadzone, full } => {
                    if v >= 0.98 { outs.extend(full) }
                    let v = if v <= deadzone { 0.0 } else { (v - deadzone) / (1.0 - deadzone) };
                    let i = if target == Side::Left { 0 } else { 1 };
                    triggers[i] = triggers[i].max(v);
                }
                TriggerMode::Button { soft, full, threshold } => {
                    if v >= threshold { outs.extend(soft) }
                    if v >= 0.98 { outs.extend(full) }
                }
            }
        }

        // Trackpads.
        let pads = [
            (self.pick(|l| l.left_pad.clone()), s.left_pad, s.pressed(Button::LeftPadClick), 1u8),
            (self.pick(|l| l.right_pad.clone()), s.right_pad, s.pressed(Button::RightPadClick), 0u8),
            (self.pick(|l| l.center_pad.clone()), s.center_pad, s.pressed(Button::CenterPadClick), 2u8),
        ];
        for (i, (mode, touch, click, hside)) in pads.into_iter().enumerate() {
            self.trackpad(i, mode.unwrap_or(PadMode::None), touch, click, hside, &mut sticks, &mut outs, &mut f);
        }

        // Gyro.
        if let Some(g) = self.pick(|l| l.gyro.clone()) {
            self.gyro(&g, s, dt, &mut sticks, &mut f);
        }

        // Continuous mouse and wheel.
        let (mx, my) = (self.mouse_acc.0.trunc(), self.mouse_acc.1.trunc());
        self.mouse_acc.0 -= mx;
        self.mouse_acc.1 -= my;
        f.mouse = (f.mouse.0 + mx as i32, f.mouse.1 + my as i32);
        let w = self.wheel_acc.trunc();
        self.wheel_acc -= w;
        f.wheel += w as i32;

        // Outputs to devices.
        for o in outs {
            match o {
                Output::Pad(PadOut::Button(i)) => f.pad.buttons[i] = true,
                Output::Pad(PadOut::Up) => f.pad.hat.1 = -1,
                Output::Pad(PadOut::Down) => f.pad.hat.1 = 1,
                Output::Pad(PadOut::Left) => f.pad.hat.0 = -1,
                Output::Pad(PadOut::Right) => f.pad.hat.0 = 1,
                Output::Pad(PadOut::LeftTrigger) => triggers[0] = 1.0,
                Output::Pad(PadOut::RightTrigger) => triggers[1] = 1.0,
                Output::Pad(PadOut::Stick(i, dir)) => sticks[i] = f32::from(dir),
                Output::Key(k) => {
                    f.keys.insert(k);
                }
                Output::Mouse(4) => f.wheel += 1,   // held: one notch a frame is too fast
                Output::Mouse(5) => f.wheel -= 1,
                Output::Mouse(n) => f.mouse_buttons |= 1 << (n - 1),
                Output::Layer(_) | Output::Toggle(_) | Output::On(_) | Output::Off(_) | Output::Set(_) => {}
            }
        }
        let axis = |v: f32| (v.clamp(-1.0, 1.0) * 32767.0).round() as i32;
        f.pad.sticks = [axis(sticks[0]), axis(sticks[1]), axis(sticks[2]), axis(sticks[3])];
        f.pad.triggers = [(triggers[0].clamp(0.0, 1.0) * 255.0).round() as i32, (triggers[1].clamp(0.0, 1.0) * 255.0).round() as i32];
        f
    }

    fn stick(&mut self, mode: &StickMode, (x, y): (f32, f32), which: usize, dt: f32, sticks: &mut [f32; 4], outs: &mut Vec<Output>) {
        let mag = (x * x + y * y).sqrt();
        match mode {
            StickMode::None => {}
            StickMode::Joystick { target, deadzone, invert_y } => {
                let scale = if mag <= *deadzone { 0.0 } else { ((mag - deadzone) / (1.0 - deadzone)).min(1.0) / mag };
                let i = if *target == Side::Left { 0 } else { 2 };
                sticks[i] += x * scale;
                sticks[i + 1] += if *invert_y { -y } else { y } * scale;
            }
            StickMode::Dpad { outputs } => {
                // Eight-way, pressed past 50 %.
                if mag > 0.5 {
                    let angle = y.atan2(x).to_degrees();   // 0 right, 90 down
                    let near = |c: f32| { let d = (angle - c + 540.0) % 360.0 - 180.0; d.abs() < 67.5 };
                    if near(-90.0) { outs.extend(outputs[0].iter().cloned()) }
                    if near(90.0) { outs.extend(outputs[1].iter().cloned()) }
                    if near(180.0) { outs.extend(outputs[2].iter().cloned()) }
                    if near(0.0) { outs.extend(outputs[3].iter().cloned()) }
                }
            }
            StickMode::Mouse { speed } => {
                let shaped = |v: f32| { let m = ((v.abs() - 0.2) / 0.8).clamp(0.0, 1.0); m * m * v.signum() };
                self.mouse_acc.0 += shaped(x) * speed * dt;
                self.mouse_acc.1 += shaped(y) * speed * dt;
            }
            StickMode::Scroll { speed } => {
                let m = ((y.abs() - 0.2) / 0.8).clamp(0.0, 1.0);
                self.wheel_acc -= m * m * y.signum() * speed * dt;
            }
            StickMode::Flick { turn } => {
                let t = &mut self.flick[which];
                let angle = x.atan2(-y).to_degrees();   // 0 forward, clockwise
                if mag > 0.9 {
                    if !t.out {
                        t.out = true;
                        t.remaining += angle / 360.0 * turn;   // the flick, played over 100 ms
                        t.rate = t.remaining.abs() / 0.1;
                    } else {
                        let d = (angle - t.angle + 540.0) % 360.0 - 180.0;
                        self.mouse_acc.0 += d / 360.0 * turn;
                    }
                    t.angle = angle;
                } else if mag < 0.7 {
                    t.out = false;
                }
                let step = t.remaining.signum() * t.remaining.abs().min(t.rate * dt);
                t.remaining -= step;
                self.mouse_acc.0 += step;
            }
            StickMode::Menu(_) => {}   // stick_menu
        }
    }

    /// A stick as a radial menu: open while pushed, an item by the angle;
    /// it fires on the stick's click, or as it returns if `on_release`.
    fn stick_menu(&mut self, which: usize, menu: Option<&Menu>, (x, y): (f32, f32), click: bool, now: Instant, outs: &mut Vec<Output>) {
        let source = ["leftStick", "rightStick"][which];
        let t = &mut self.sticks[which];
        let Some(menu) = menu else {
            if t.menu.take().is_some() {
                self.menu_events.push(serde_json::json!({"t": "menu", "source": source, "open": false}));
            }
            return;
        };
        let mag = (x * x + y * y).sqrt();
        let was = t.menu;
        let clicked = click && !t.clicked;
        t.clicked = click;
        let now_at = if mag > 0.5 { Some(menu.at(x, y, 0.0)) } else if mag < 0.3 { None } else { was };
        let fire = match (was, now_at) {
            (Some(Some(i)), None) if menu.on_release => Some(i),
            (_, Some(Some(i))) if clicked => Some(i),
            _ => None,
        };
        if let Some(i) = fire {
            self.pulses.push((menu.outputs[i].clone(), now + TAP));
            outs.extend(menu.outputs[i].iter().cloned());
        }
        let t = &mut self.sticks[which];
        if now_at != was {
            t.menu = now_at;
            self.menu_events.push(menu.event(source, now_at.is_some(), now_at.flatten()));
        }
    }

    #[allow(clippy::too_many_arguments)]
    fn trackpad(&mut self, i: usize, mode: PadMode, t: Touch, click: bool, hside: u8, sticks: &mut [f32; 4], outs: &mut Vec<Output>, f: &mut Frame) {
        let source = ["leftPad", "rightPad", "centerPad"][i];
        let track = &mut self.pads[i];
        let last = track.last.take();
        let clicked = click && !track.clicked;
        track.clicked = click;
        if !matches!(mode, PadMode::Menu(_)) && track.menu.take().is_some() {
            self.menu_events.push(serde_json::json!({"t": "menu", "source": source, "open": false}));
        }
        let track = &mut self.pads[i];
        if t.touching {
            track.last = Some((t.x, t.y));
        }
        match mode {
            PadMode::None => {}
            PadMode::Mouse { speed } => {
                if let (true, Some((lx, ly))) = (t.touching, last) {
                    self.mouse_acc.0 += (t.x - lx) * speed;
                    self.mouse_acc.1 += (t.y - ly) * speed * 0.62;   // the pad is wider than tall
                }
            }
            PadMode::Scroll { step, haptics } => {
                if let (true, Some((_, ly))) = (t.touching, last) {
                    track.scroll += t.y - ly;
                    while track.scroll.abs() >= step {
                        let dir = track.scroll.signum();
                        track.scroll -= dir * step;
                        f.wheel -= dir as i32;
                        if haptics { f.haptics.push((hside, 600)) }
                    }
                } else if !t.touching {
                    track.scroll = 0.0;
                }
            }
            PadMode::Joystick { target, deadzone } => {
                if t.touching {
                    let (x, y) = ((t.x - 0.5) * 2.0, (t.y - 0.5) * 2.0);
                    let mag = (x * x + y * y).sqrt();
                    if mag > deadzone {
                        let scale = ((mag - deadzone) / (1.0 - deadzone)).min(1.0) / mag;
                        let j = if target == Side::Left { 0 } else { 2 };
                        sticks[j] += x * scale;
                        sticks[j + 1] += y * scale;
                    }
                }
            }
            PadMode::Regions { rows, cols, outputs, on_click, haptics } => {
                let region = t.touching.then(|| {
                    let r = ((t.y * rows as f32) as usize).min(rows - 1);
                    let c = ((t.x * cols as f32) as usize).min(cols - 1);
                    r * cols + c
                });
                if haptics && region.is_some() && region != track.region && !on_click {
                    f.haptics.push((hside, 500));
                }
                track.region = region;
                if let Some(r) = region {
                    if !on_click || click {
                        outs.extend(outputs[r].iter().cloned());
                    }
                }
            }
            PadMode::Button { touch } => {
                if t.touching {
                    outs.extend(touch);
                }
            }
            PadMode::Menu(menu) => {
                let was = track.menu;
                let now_at = t.touching.then(|| menu.at(t.x * 2.0 - 1.0, t.y * 2.0 - 1.0, 0.3));
                let fire = match (was, now_at) {
                    (Some(Some(i)), None) if menu.on_release => Some(i),
                    (_, Some(Some(i))) if clicked => Some(i),
                    _ => None,
                };
                if now_at.flatten() != was.flatten() && now_at.flatten().is_some() {
                    f.haptics.push((hside, 500));
                }
                if now_at != was {
                    track.menu = now_at;
                    self.menu_events.push(menu.event(source, now_at.is_some(), now_at.flatten()));
                }
                if let Some(i) = fire {
                    let until = self.last.unwrap_or_else(Instant::now) + TAP;
                    self.pulses.push((menu.outputs[i].clone(), until));
                    outs.extend(menu.outputs[i].iter().cloned());
                }
            }
        }
    }

    fn gyro(&mut self, g: &Gyro, s: &State, dt: f32, sticks: &mut [f32; 4], f: &mut Frame) {
        let raw = s.gyro.map(|v| v as f32);
        // The bias, learnt while the pad is still.
        let t = &mut self.gyro;
        let mut still = true;
        for k in 0..3 {
            t.fast[k] += (raw[k] - t.fast[k]) * 0.2;
            if (raw[k] - t.fast[k]).abs() > 40.0 || (raw[k] - t.bias[k]).abs() > 400.0 {
                still = false;
            }
        }
        if still {
            t.settled = t.settled.saturating_add(1);
            if t.settled > 30 {
                for k in 0..3 {
                    t.bias[k] += (raw[k] - t.bias[k]) * 0.02;
                }
            }
        } else {
            t.settled = 0;
        }
        let toggle_down = matches!(g.enable, GyroEnable::Toggle(b) if s.pressed(b));
        if toggle_down && !t.toggle_was {
            t.toggled = !t.toggled;
        }
        t.toggle_was = toggle_down;
        let on = match &g.enable {
            GyroEnable::Always => true,
            GyroEnable::WhileHeld(b) => s.pressed(*b),
            GyroEnable::UnlessHeld(b) => !s.pressed(*b),
            GyroEnable::Toggle(_) => t.toggled,
            GyroEnable::WhileTouching(w) => match w {
                Touched::LeftPad => s.left_pad.touching,
                Touched::RightPad => s.right_pad.touching,
                Touched::CenterPad => s.center_pad.touching,
                Touched::LeftStick => s.pressed(Button::LeftStickTouch),
                Touched::RightStick => s.pressed(Button::RightStickTouch),
            },
        };
        if !on {
            return;
        }
        let dps = |k: usize| {
            let v = (raw[k] - t.bias[k]) / GYRO_LSB_PER_DPS;
            if v.abs() < 0.6 { 0.0 } else { v }   // what is left of the noise
        };
        // Pitch about x, yaw about y (or roll about z), turning right and up positive.
        let mut yaw = -dps(if g.roll_as_yaw { 2 } else { 1 });
        let mut pitch = -dps(0);
        if g.invert_x { yaw = -yaw }
        if g.invert_y { pitch = -pitch }
        match g.mode {
            GyroMode::Off => {}
            GyroMode::Mouse { sensitivity } => {
                self.mouse_acc.0 += yaw * dt * sensitivity;
                self.mouse_acc.1 += pitch * dt * sensitivity;
            }
            GyroMode::Joystick { target, full_dps } => {
                let j = if target == Side::Left { 0 } else { 2 };
                sticks[j] += yaw / full_dps;
                sticks[j + 1] += pitch / full_dps;
            }
        }
        let _ = &f;
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    fn st(buttons: &[Button]) -> State {
        let mut s = State::default();
        for b in buttons {
            s.set(*b, true);
        }
        s
    }

    #[test]
    fn with_no_layout_the_game_gets_the_pad_itself() {
        let mut p = Player::new(Layout::default());
        let mut s = st(&[Button::South, Button::DpadUp, Button::LeftPaddle1]);
        s.left_stick = (1.0, 0.0);
        s.right_trigger = 1.0;
        let f = p.frame(&s, Instant::now());
        assert!(f.pad.buttons[0]);
        assert_eq!(f.pad.hat, (0, -1));
        assert_eq!(f.pad.sticks[0], 32767);
        assert_eq!(f.pad.triggers[1], 255);
        assert!(f.keys.is_empty());   // the paddle does nothing
    }

    #[test]
    fn a_button_can_push_a_stick() {
        // Descenders' tricks: a bumper with the right stick pushed up.
        let l = Layout::parse(&json!({"buttons": {"lb": ["pad:lb", "pad:rs_up"], "rb": ["pad:lb", "pad:rs_down"]}}));
        let mut p = Player::new(l);
        let f = p.frame(&st(&[Button::LeftBumper]), Instant::now());
        assert!(f.pad.buttons[4]);
        assert_eq!(f.pad.sticks[3], -32767);
        let f = p.frame(&st(&[Button::RightBumper]), Instant::now());
        assert!(f.pad.buttons[4] && !f.pad.buttons[5]);
        assert_eq!(f.pad.sticks[3], 32767);
        assert_eq!(p.frame(&st(&[]), Instant::now()).pad.sticks[3], 0);
    }

    #[test]
    fn action_sets_and_layers_on_and_off() {
        let l = Layout::parse(&json!({
            "buttons": {"a": "key:space", "select": "set:drive", "l4": "on:alt", "r4": "off:alt"},
            "layers": {"alt": {"buttons": {"a": "key:e"}}},
            "sets": {"drive": {"buttons": {"a": "key:w", "select": "set:"}}}
        }));
        let mut p = Player::new(l);
        let t = Instant::now();
        let space = keycode("space").unwrap();
        assert!(p.frame(&st(&[Button::South]), t).keys.contains(&space));
        p.frame(&st(&[]), t);
        p.frame(&st(&[Button::LeftPaddle1]), t);
        p.frame(&st(&[]), t);
        p.frame(&st(&[Button::LeftPaddle1]), t);   // on twice is still on
        p.frame(&st(&[]), t);
        assert!(p.frame(&st(&[Button::South]), t).keys.contains(&keycode("e").unwrap()), "the layer is on");
        p.frame(&st(&[]), t);
        p.frame(&st(&[Button::Select]), t);
        p.frame(&st(&[]), t);
        assert!(p.frame(&st(&[Button::South]), t).keys.contains(&keycode("w").unwrap()), "the set, its layers gone");
        p.frame(&st(&[]), t);
        p.frame(&st(&[Button::Select]), t);
        p.frame(&st(&[]), t);
        assert!(p.frame(&st(&[Button::South]), t).keys.contains(&space), "back to the base");
    }

    #[test]
    fn a_tap_plays_briefly_as_a_button_goes_down() {
        let l = Layout::parse(&json!({"buttons": {"a": {"press": "pad:a", "tap": "key:q"}}}));
        let mut p = Player::new(l);
        let t = Instant::now();
        let q = keycode("q").unwrap();
        let f = p.frame(&st(&[Button::South]), t);
        assert!(f.keys.contains(&q) && f.pad.buttons[0]);
        let f = p.frame(&st(&[Button::South]), t + Duration::from_millis(200));
        assert!(!f.keys.contains(&q) && f.pad.buttons[0], "held, only the press");
    }

    #[test]
    fn a_trackpad_button_plays_while_touched() {
        let l = Layout::parse(&json!({"rightPad": {"mode": "button", "touch": "key:f"}}));
        let mut p = Player::new(l);
        let mut s = State::default();
        s.right_pad = Touch { touching: true, x: 0.2, y: 0.9 };
        assert!(p.frame(&s, Instant::now()).keys.contains(&keycode("f").unwrap()));
        s.right_pad.touching = false;
        assert!(p.frame(&s, Instant::now()).keys.is_empty());
    }

    #[test]
    fn a_touch_menu_shows_and_fires_on_click() {
        let l = Layout::parse(&json!({"rightPad": {"mode": "menu", "kind": "grid", "outputs": ["key:1", "key:2", "key:3", "key:4"], "labels": ["One", "Two", "Three", "Four"]}}));
        let mut p = Player::new(l);
        let t = Instant::now();
        let mut s = State::default();
        s.right_pad = Touch { touching: true, x: 0.8, y: 0.2 };   // top right: Two
        let f = p.frame(&s, t);
        assert!(f.keys.is_empty(), "hovering sends nothing");
        let e = p.menu_events.drain(..).last().unwrap();
        assert_eq!((e["open"].clone(), e["at"].clone(), e["labels"][1].clone()), (json!(true), json!(1), json!("Two")));
        s.set(Button::RightPadClick, true);
        assert!(p.frame(&s, t).keys.contains(&keycode("2").unwrap()));
        s.right_pad.touching = false;
        s.set(Button::RightPadClick, false);
        p.frame(&s, t + Duration::from_millis(100));
        assert_eq!(p.menu_events.drain(..).last().unwrap()["open"], json!(false));
    }

    #[test]
    fn a_radial_stick_menu_fires_as_it_returns() {
        let l = Layout::parse(&json!({"leftStick": {"mode": "menu", "kind": "radial", "fire": "release", "outputs": ["key:1", "key:2", "key:3", "key:4"]}}));
        let mut p = Player::new(l);
        let t = Instant::now();
        let mut s = State::default();
        s.left_stick = (1.0, 0.0);   // right: the second of four, clockwise from the top
        assert!(p.frame(&s, t).keys.is_empty());
        assert_eq!(p.menu_events.drain(..).last().unwrap()["at"], json!(1));
        s.left_stick = (0.0, 0.0);
        let f = p.frame(&s, t);
        assert!(f.keys.contains(&keycode("2").unwrap()));
        assert!(f.pad.sticks == [0; 4], "a menu is not a stick");
    }

    #[test]
    fn paddles_chords_and_keys() {
        let l = Layout::parse(&json!({"buttons": {"l4": "pad:a", "r4": "key:Control_L+c", "lb+a": "key:q"}}));
        let mut p = Player::new(l);
        let f = p.frame(&st(&[Button::LeftPaddle1, Button::RightPaddle1]), Instant::now());
        assert!(f.pad.buttons[0]);
        assert_eq!(f.keys, HashSet::from([29, 46]));
        let f = p.frame(&st(&[Button::LeftBumper, Button::South]), Instant::now());
        assert!(f.keys.contains(&16));
        assert!(!f.pad.buttons[0], "the chord replaces a's own output");
        assert!(f.pad.buttons[4], "the modifier keeps its own");
    }

    #[test]
    fn long_press_taps_on_a_short_press_and_holds_on_a_long_one() {
        let l = Layout::parse(&json!({"buttons": {"y": {"press": "pad:y", "long": "key:Tab", "longMs": 300}}}));
        let mut p = Player::new(l);
        let t0 = Instant::now();
        assert!(!p.frame(&st(&[Button::North]), t0).pad.buttons[2], "nothing until it is known which");
        let f = p.frame(&State::default(), t0 + Duration::from_millis(100));
        assert!(f.pad.buttons[2], "a short press is a tap");
        p.frame(&State::default(), t0 + Duration::from_millis(200));
        let t1 = t0 + Duration::from_secs(1);
        p.frame(&st(&[Button::North]), t1);
        let f = p.frame(&st(&[Button::North]), t1 + Duration::from_millis(350));
        assert!(f.keys.contains(&15));
        assert!(!f.pad.buttons[2]);
        let f = p.frame(&State::default(), t1 + Duration::from_millis(400));
        assert!(f.keys.is_empty() && !f.pad.buttons[2], "a long press is not also a tap");
    }

    #[test]
    fn held_and_toggled_layers() {
        let l = Layout::parse(&json!({
            "buttons": {"l5": "layer:alt", "r5": "toggle:menu"},
            "layers": {"alt": {"buttons": {"a": "key:e"}}, "menu": {"rightStick": {"mode": "mouse", "speed": 1000}}}
        }));
        let mut p = Player::new(l);
        let t = Instant::now();
        // The layer is held from the frame after its button.
        p.frame(&st(&[Button::LeftPaddle2]), t);
        let f = p.frame(&st(&[Button::LeftPaddle2, Button::South]), t);
        assert!(f.keys.contains(&18) && !f.pad.buttons[0]);
        p.frame(&State::default(), t);
        let f = p.frame(&st(&[Button::South]), t);
        assert!(f.pad.buttons[0], "let go: a is a again");
        p.frame(&st(&[Button::RightPaddle2]), t);
        p.frame(&State::default(), t);
        let mut s = State::default();
        s.right_stick = (1.0, 0.0);
        p.frame(&s, t);
        let f = p.frame(&s, t + Duration::from_millis(50));
        assert!(f.mouse.0 > 0 && f.pad.sticks[2] == 0, "toggled: the stick is a mouse");
    }

    #[test]
    fn sticks_as_keys_mouse_and_flick() {
        let l = Layout::parse(&json!({"leftStick": {"mode": "wasd"}, "rightStick": {"mode": "flick", "turn": 3600}}));
        let mut p = Player::new(l);
        let mut s = State::default();
        s.left_stick = (0.0, -1.0);
        s.right_stick = (1.0, 0.0);   // flicked right: a quarter turn
        let t = Instant::now();
        let mut total = 0;
        for i in 0..30 {
            let f = p.frame(&s, t + Duration::from_millis(8 * i));
            assert!(f.keys.contains(&17));
            total += f.mouse.0;
        }
        assert!((total - 900).abs() <= 2, "{total}");
    }

    #[test]
    fn trackpad_scroll_ticks_with_haptics_and_regions() {
        let l = Layout::parse(&json!({"leftPad": {"mode": "scroll", "step": 0.1}, "rightPad": {"mode": "buttons", "rows": 1, "cols": 2, "outputs": ["key:1", "key:2"]}}));
        let mut p = Player::new(l);
        let t = Instant::now();
        let mut s = State::default();
        s.left_pad = Touch { touching: true, x: 0.5, y: 0.2 };
        p.frame(&s, t);
        s.left_pad.y = 0.45;
        s.right_pad = Touch { touching: true, x: 0.8, y: 0.5 };
        let f = p.frame(&s, t);
        assert_eq!(f.wheel, -2);
        assert!(f.haptics.iter().filter(|h| h.0 == 1).count() == 2);
        assert!(f.keys.contains(&3) && !f.keys.contains(&2));
    }

    #[test]
    fn gyro_turns_the_mouse_only_while_enabled() {
        let l = Layout::parse(&json!({"gyro": {"mode": "mouse", "sensitivity": 10, "enable": "touch:r3"}}));
        let mut p = Player::new(l);
        let t = Instant::now();
        let mut s = State::default();
        for i in 0..60 {
            p.frame(&s, t + Duration::from_millis(8 * i));   // still: learns no bias
        }
        s.gyro = [0, -(GYRO_LSB_PER_DPS * 90.0) as i16, 0];   // turning right at 90 °/s
        let off = p.frame(&s, t + Duration::from_millis(500));
        assert_eq!(off.mouse, (0, 0));
        s.set(Button::RightStickTouch, true);
        let mut x = 0;
        for i in 1..=12 {
            x += p.frame(&s, t + Duration::from_millis(500 + 8 * i)).mouse.0;
        }
        assert!((80..=90).contains(&x), "{x}");   // ~0.1 s at 90 °/s, 10 px per degree
    }
}
