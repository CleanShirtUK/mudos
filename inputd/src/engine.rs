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

/// Xbox 360 pad buttons for the engine's own (Phase A) default layout.
const GAME_BUTTONS: [(Button, u16); 10] = [
    (Button::South, uinput::BTN_SOUTH),
    (Button::East, uinput::BTN_EAST),
    (Button::North, uinput::BTN_NORTH),
    (Button::West, uinput::BTN_WEST),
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

/// The game's view of a pad's state under the default layout.
pub fn game_view(s: &State, suppressed: u64) -> GamePad {
    let on = |b: Button| s.pressed(b) && suppressed & (1u64 << b as u8) == 0;
    let mut out = GamePad::default();
    for (i, (b, _)) in GAME_BUTTONS.iter().enumerate() {
        out.buttons[i] = on(*b);
    }
    out.hat = (
        on(Button::DpadRight) as i32 - on(Button::DpadLeft) as i32,
        on(Button::DpadDown) as i32 - on(Button::DpadUp) as i32,
    );
    let axis = |v: f32| (v * 32767.0).round().clamp(-32768.0, 32767.0) as i32;
    out.sticks = [axis(s.left_stick.0), axis(s.left_stick.1), axis(s.right_stick.0), axis(s.right_stick.1)];
    out.triggers = [(s.left_trigger * 255.0).round() as i32, (s.right_trigger * 255.0).round() as i32];
    out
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
    out
}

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
    pub style: &'static str,
    pub dev: crate::ucis::Device,
    pub pad: uinput::Pad,
    pub state: State,
    pub shown: GamePad,
    pub suppressed: u64,
    pub rumble_until: Option<Instant>,
    pub opened: Instant,
    pub keys_shown: [u64; 12],
}

impl Player {
    pub fn describe(&self, player: usize) -> Value {
        json!({
            "id": self.id,
            "name": self.name,
            "style": self.style,
            "player": player,
            "touchpads": self.dev.layout.touchpads,
            "gyro": self.dev.layout.has_gyro,
            "paddles": self.dev.layout.paddles,
            "battery": -1,
            "wired": true,
        })
    }

    /// A new state from the pad: tell the shell, and the game in game mode.
    pub fn update(&mut self, state: State, mode: Mode) -> Vec<Value> {
        let events = shell_events(self.id, &self.state, &state);
        self.state = state;
        // A suppressed button is free again once it is let go.
        self.suppressed &= state.buttons;
        if mode == Mode::Game {
            self.show(game_view(&state, self.suppressed | shell_only_mask()));
        }
        events
    }

    /// The game gets the pad (true) or loses it to the shell (false).
    pub fn set_mode(&mut self, mode: Mode) {
        match mode {
            Mode::Shell => self.show(GamePad::default()),
            Mode::Game => {
                self.suppressed = self.state.buttons;
                self.show(game_view(&self.state, self.suppressed | shell_only_mask()));
            }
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

    pub fn rumble_for(&mut self, ms: u32) {
        let _ = self.dev.rumble(0x5000, 0x9000);
        self.rumble_until = Some(Instant::now() + Duration::from_millis(ms as u64));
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

    fn pressed(buttons: &[Button]) -> State {
        let mut s = State::default();
        for b in buttons {
            s.set(*b, true);
        }
        s
    }

    #[test]
    fn the_game_sees_buttons_dpad_sticks_and_triggers() {
        let mut s = pressed(&[Button::South, Button::DpadLeft, Button::DpadDown]);
        s.left_stick = (1.0, -1.0);
        s.right_trigger = 1.0;
        let v = game_view(&s, 0);
        assert!(v.buttons[0]);
        assert_eq!(v.hat, (-1, 1));
        assert_eq!(v.sticks[0], 32767);
        assert_eq!(v.sticks[1], -32767);
        assert_eq!(v.triggers, [0, 255]);
    }

    #[test]
    fn a_button_held_when_the_game_gets_the_pad_back_stays_off_until_released() {
        let s = pressed(&[Button::East]);
        let v = game_view(&s, 1u64 << Button::East as u8);
        assert!(!v.buttons[1]);
        let v = game_view(&s, 0);
        assert!(v.buttons[1]);
    }

    #[test]
    fn the_guide_never_reaches_the_game() {
        let s = pressed(&[Button::Guide, Button::Quick]);
        assert_eq!(game_view(&s, shell_only_mask()), GamePad::default());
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
