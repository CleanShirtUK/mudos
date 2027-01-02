//! Routing: each pad's input goes to the shell always, and to the game only in
//! game mode. In shell mode the game's pad sits at rest; buttons still held
//! when the game gets the pad back stay off until they are let go, so the
//! press that closed the on-screen keyboard never reaches the game.

use std::time::{Duration, Instant};

use serde_json::{json, Value};

use crate::ucis::{Button, State, Touch};
use crate::uinput::{self, FfRequest};

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Mode {
    Game,
    Shell,
}

impl Mode {
    pub fn parse(s: &str) -> Option<Mode> {
        match s {
            "game" => Some(Mode::Game),
            "shell" => Some(Mode::Shell),
            _ => None,
        }
    }
    pub fn name(self) -> &'static str {
        match self {
            Mode::Game => "game",
            Mode::Shell => "shell",
        }
    }
}

/// The buttons that only ever go to the shell (the Guide and the Quick Access
/// button open Mudos's menus, in every mode).
const SHELL_ONLY: [Button; 3] = [Button::Guide, Button::Quick, Button::Quick2];

/// The game's pad's buttons, in the order of `GamePad::buttons` (layout.rs's `PadOut::Button`).
const GAME_BUTTONS: [(Button, u16); 10] = [
    (Button::South, uinput::BTN_SOUTH),
    (Button::East, uinput::BTN_EAST),
    (Button::North, uinput::BTN_Y),
    (Button::West, uinput::BTN_X),
    (Button::LeftBumper, uinput::BTN_TL),
    (Button::RightBumper, uinput::BTN_TR),
    (Button::Select, uinput::BTN_SELECT),
    (Button::Start, uinput::BTN_START),
    (Button::LeftStick, uinput::BTN_THUMBL),
    (Button::RightStick, uinput::BTN_THUMBR),
];

/// What the game's pad shows: the values written last.
#[derive(Clone, Copy, Debug, PartialEq, Default)]
pub struct GamePad {
    pub buttons: [bool; GAME_BUTTONS.len()],
    pub hat: (i32, i32),
    pub sticks: [i32; 4],
    pub triggers: [i32; 2],
}

/// The buttons of these names the game's pad has, by their place in it.
pub fn game_buttons(names: &[String]) -> Vec<usize> {
    GAME_BUTTONS.iter().enumerate()
        .filter(|(_, (b, _))| names.iter().any(|n| n == b.name()))
        .map(|(i, _)| i).collect()
}

/// A view of the pad with a tap's buttons held as well, while it lasts.
fn with_tap(mut view: GamePad, tap: Option<&(Vec<usize>, Instant)>, now: Instant) -> GamePad {
    if let Some((buttons, _)) = tap.filter(|(_, until)| now < *until) {
        for b in buttons {
            view.buttons[*b] = true;
        }
    }
    view
}

/// Write the differences between two game views to the pad.
pub fn write_game(dev: &mut uinput::Device, from: &GamePad, to: &GamePad) {
    for (i, (_, code)) in GAME_BUTTONS.iter().enumerate() {
        if from.buttons[i] != to.buttons[i] {
            dev.event(uinput::EV_KEY, *code, to.buttons[i] as i32);
        }
    }
    if from.hat.0 != to.hat.0 { dev.event(uinput::EV_ABS, uinput::ABS_HAT0X, to.hat.0) }
    if from.hat.1 != to.hat.1 { dev.event(uinput::EV_ABS, uinput::ABS_HAT0Y, to.hat.1) }
    let sticks = [uinput::ABS_X, uinput::ABS_Y, uinput::ABS_RX, uinput::ABS_RY];
    for (i, code) in sticks.iter().enumerate() {
        if from.sticks[i] != to.sticks[i] {
            dev.event(uinput::EV_ABS, *code, to.sticks[i]);
        }
    }
    let triggers = [uinput::ABS_Z, uinput::ABS_RZ];
    for (i, code) in triggers.iter().enumerate() {
        if from.triggers[i] != to.triggers[i] {
            dev.event(uinput::EV_ABS, *code, to.triggers[i]);
        }
    }
}

/// The shell's messages for what changed between two states of pad `id`.
pub fn shell_events(id: u32, from: &State, to: &State) -> Vec<Value> {
    let mut out = Vec::new();
    for b in Button::ALL {
        if from.pressed(b) != to.pressed(b) {
            out.push(json!({"t": "b", "id": id, "b": b.name(), "v": to.pressed(b) as u8}));
        }
    }
    // The shell's SDL ranges: sticks -32768..32767 (down and right positive),
    // triggers 0..32767. Send a stick only when it moved a step (1/512).
    let stick = |v: f32| (v * 32767.0).round() as i32;
    let trigger = |v: f32| (v * 32767.0).round() as i32;
    let axes = [
        ("leftx", stick(from.left_stick.0), stick(to.left_stick.0)),
        ("lefty", stick(from.left_stick.1), stick(to.left_stick.1)),
        ("rightx", stick(from.right_stick.0), stick(to.right_stick.0)),
        ("righty", stick(from.right_stick.1), stick(to.right_stick.1)),
        ("lt", trigger(from.left_trigger), trigger(to.left_trigger)),
        ("rt", trigger(from.right_trigger), trigger(to.right_trigger)),
    ];
    for (name, a, b) in axes {
        if (a - b).abs() >= 64 || (a != b && (b == 0 || b.abs() >= 32700)) {
            out.push(json!({"t": "a", "id": id, "a": name, "v": b}));
        }
    }
    for (tp, a, b) in [(0u8, from.left_pad, to.left_pad), (1u8, from.right_pad, to.right_pad)] {
        if let Some(m) = touch_event(id, tp, &a, &b) {
            out.push(m);
        }
    }
    // A handheld's own volume keys: the shell's, in every mode.
    for (code, name) in SHELL_KEYS {
        if from.key(code) != to.key(code) {
            out.push(json!({"t": "key", "id": id, "key": name, "v": to.key(code) as u8}));
        }
    }
    out
}

/// Keys a pad's composite carries that the shell answers (volume, with its
/// on-screen display): never passed on to the virtual keyboard.
pub const SHELL_KEYS: [(u16, &str); 3] = [(113, "mute"), (114, "volume_down"), (115, "volume_up")];

fn touch_event(id: u32, tp: u8, from: &Touch, to: &Touch) -> Option<Value> {
    let moved = (from.x - to.x).abs() > 0.0005 || (from.y - to.y).abs() > 0.0005;
    if from.touching == to.touching && !(to.touching && moved) {
        return None;
    }
    let r = |v: f32| (v * 10000.0).round() / 10000.0;
    Some(json!({"t": "tp", "id": id, "tp": tp, "down": to.touching, "x": r(to.x), "y": r(to.y)}))
}

/// One physical pad and the pad the game sees for it.
pub struct Player {
    pub id: u32,
    pub composite: String,
    pub name: String,
    /// Its Bluetooth address, if it came over Bluetooth ("" if not).
    pub address: String,
    pub style: &'static str,
    /// What SDL should call it (SDL_GAMECONTROLLERTYPE), if not an Xbox pad.
    pub sdl_type: Option<&'static str>,
    pub dev: crate::ucis::Device,
    pub pad: uinput::Pad,
    pub state: State,
    pub shown: GamePad,
    pub suppressed: u64,
    pub rumble_until: Option<Instant>,
    pub opened: Instant,
    /// The game's layout, played on every frame in game mode.
    pub play: crate::layout::Player,
    /// What the last frame held on the shared keyboard and mouse, and the
    /// motion not yet sent.
    pub keys: std::collections::HashSet<u16>,
    pub mouse_buttons: u16,
    pub mouse: (i32, i32),
    pub wheel: i32,
    /// For the shell, from playing the layout (menus to draw).
    pub events: Vec<Value>,
    /// Buttons Mudos presses in the game for the player (an emulator's own
    /// menu, from the Guide), and when it lets go.
    pub tap: Option<(Vec<usize>, Instant)>,
}

impl Player {
    pub fn describe(&self, player: usize) -> Value {
        json!({
            "id": self.id,
            "name": self.name,
            "address": self.address,
            "style": self.style,
            "player": player,
            "touchpads": self.dev.layout.touchpads,
            "gyro": self.dev.layout.has_gyro,
            "paddles": self.dev.layout.paddles,
            "battery": -1,
            "wired": self.address.is_empty(),
        })
    }

    /// A new state from the pad: tell the shell, and the game in game mode.
    pub fn update(&mut self, state: State, mode: Mode, now: Instant) -> Vec<Value> {
        let events = shell_events(self.id, &self.state, &state);
        self.state = state;
        // A suppressed button is free again once it is let go.
        self.suppressed &= state.buttons;
        if mode == Mode::Game {
            self.play_frame(now);
        }
        events
    }

    /// Play the layout on the pad's state as it is now (also between
    /// reports: a held stick keeps moving the mouse).
    pub fn play_frame(&mut self, now: Instant) {
        let mut s = self.state;
        s.buttons &= !(self.suppressed | shell_only_mask());
        let f = self.play.frame(&s, now);
        self.show(with_tap(f.pad, self.tap.as_ref(), now));
        if self.tap.as_ref().is_some_and(|(_, until)| now >= *until) {
            self.tap = None;
        }
        self.mouse.0 += f.mouse.0;
        self.mouse.1 += f.mouse.1;
        self.wheel += f.wheel;
        self.keys = f.keys;
        self.mouse_buttons = f.mouse_buttons;
        for (side, us) in f.haptics {
            let _ = self.dev.pulse(side, us, 10000, 1);
        }
        for mut e in self.play.menu_events.drain(..) {
            e["id"] = json!(self.id);
            self.events.push(e);
        }
    }

    /// What playing the layout has for the shell (menus to draw) since last asked.
    pub fn take_events(&mut self) -> Vec<Value> {
        std::mem::take(&mut self.events)
    }

    /// The game gets the pad (game) or loses it to the shell (shell).
    pub fn set_mode(&mut self, mode: Mode, now: Instant) {
        match mode {
            Mode::Shell => {
                self.tap = None;
                self.show(GamePad::default());
                self.play.reset();
                self.events.push(json!({"t": "menu", "id": self.id, "open": false}));   // every menu closes
                self.keys.clear();
                self.mouse_buttons = 0;
                self.mouse = (0, 0);
                self.wheel = 0;
            }
            Mode::Game => {
                self.suppressed = self.state.buttons;
                self.play_frame(now);
            }
        }
    }

    pub fn set_layout(&mut self, layout: crate::layout::Layout, mode: Mode, now: Instant) {
        self.play.set_layout(layout);
        if mode == Mode::Game {
            // Whatever is held now was pressed under the old layout.
            self.suppressed = self.state.buttons;
            self.play_frame(now);
        }
    }

    /// Presses buttons in the game, in game mode only: play_frame lets go.
    pub fn tap(&mut self, buttons: Vec<usize>, ms: u32, mode: Mode, now: Instant) {
        if mode == Mode::Game && !buttons.is_empty() {
            self.tap = Some((buttons, now + Duration::from_millis(ms as u64)));
            self.play_frame(now);
        }
    }

    fn show(&mut self, view: GamePad) {
        if view == self.shown {
            return;
        }
        write_game(&mut self.pad.dev, &self.shown, &view);
        if self.pad.dev.frame().is_ok() {
            self.shown = view;
        }
    }

    /// The game's rumble requests, played on the pad.
    pub fn force_feedback(&mut self) {
        for req in self.pad.force_feedback() {
            match req {
                FfRequest::Play(r) => {
                    let _ = self.dev.rumble(r.strong, r.weak);
                    self.rumble_until = (r.length_ms > 0)
                        .then(|| Instant::now() + Duration::from_millis(r.length_ms as u64));
                }
                FfRequest::Stop => {
                    let _ = self.dev.rumble(0, 0);
                    self.rumble_until = None;
                }
            }
        }
    }

    /// Shakes it; false if it would not take it.
    pub fn rumble_for(&mut self, ms: u32) -> bool {
        let taken = self.dev.rumble(0x5000, 0x9000).is_ok();
        self.rumble_until = Some(Instant::now() + Duration::from_millis(ms as u64));
        taken
    }

    pub fn tick(&mut self, now: Instant) {
        if self.rumble_until.is_some_and(|t| now >= t) {
            let _ = self.dev.rumble(0, 0);
            self.rumble_until = None;
        }
    }
}

fn shell_only_mask() -> u64 {
    SHELL_ONLY.iter().fold(0, |m, b| m | 1u64 << *b as u8)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn volume_keys_go_to_the_shell() {
        let mut up = State::default();
        up.set_key(115, true);
        let events = shell_events(1, &State::default(), &up);
        assert!(events.iter().any(|e| e["t"] == "key" && e["key"] == "volume_up" && e["v"] == 1));
        let events = shell_events(1, &up, &State::default());
        assert!(events.iter().any(|e| e["key"] == "volume_up" && e["v"] == 0));
    }

    #[test]
    fn a_tap_holds_its_buttons_and_lets_go() {
        let names = ["select".to_owned(), "start".to_owned(), "guide".to_owned(), "nonsense".to_owned()];
        let buttons = game_buttons(&names);
        assert_eq!(buttons.len(), 2);       // the Guide is never the game's
        let now = Instant::now();
        let mut held = GamePad::default();
        held.buttons[0] = true;
        let tap = (buttons, now + Duration::from_millis(100));
        let view = with_tap(held, Some(&tap), now);
        assert!(view.buttons[0] && view.buttons[6] && view.buttons[7]);
        assert_eq!(with_tap(held, Some(&tap), now + Duration::from_millis(100)), held);
        assert_eq!(with_tap(held, None, now), held);
    }

    fn pressed(buttons: &[Button]) -> State {
        let mut s = State::default();
        for b in buttons {
            s.set(*b, true);
        }
        s
    }

    #[test]
    fn the_shell_hears_presses_sticks_and_trackpads() {
        let from = State::default();
        let mut to = pressed(&[Button::RightPaddle1]);
        to.left_stick = (0.5, 0.0);
        to.right_pad = Touch { touching: true, x: 0.25, y: 0.75 };
        let events = shell_events(3, &from, &to);
        assert!(events.contains(&json!({"t": "b", "id": 3, "b": "r4", "v": 1})));
        assert!(events.contains(&json!({"t": "a", "id": 3, "a": "leftx", "v": 16384})));
        assert!(events.contains(&json!({"t": "tp", "id": 3, "tp": 1, "down": true, "x": 0.25, "y": 0.75})));
        // A stick that barely moved is not sent again.
        let mut nudged = to;
        nudged.left_stick = (0.501, 0.0);
        assert!(shell_events(3, &to, &nudged).is_empty());
    }
}
