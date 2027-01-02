//! mudos-inputd: Mudos's input engine (docs/input-engine.md).
//!
//!   mudos-inputd [--socket PATH] [--allow-cgroup CGROUP]...
//!   mudos-inputd --release      give every pad back to InputPlumber's defaults

mod engine;
mod layout;
mod plumber;
mod shell;
mod ucis;
mod uinput;

use std::collections::{HashMap, HashSet};
use std::path::PathBuf;
use std::sync::atomic::{AtomicBool, Ordering};
use std::time::{Duration, Instant};

use serde_json::json;

use engine::{Mode, Player};

static STOP: AtomicBool = AtomicBool::new(false);

extern "C" fn on_signal(_: libc::c_int) {
    STOP.store(true, Ordering::SeqCst);
}

/// How long a pad's unified gamepad has to appear once asked for.
const PAIR_TIMEOUT: Duration = Duration::from_secs(8);
/// How long a composite must have been there before it is taken: InputPlumber
/// is still adding its sources at first (the Deck's at boot, a second apart).
const SETTLE: Duration = Duration::from_secs(3);
/// A composite given back is asked for again after these waits (doubling),
/// while the shell has the screen, so a game never loses its pad to a retry.
const RETRY_FIRST: Duration = Duration::from_secs(5);
const RETRY_TRIES: u32 = 4;
/// How long a new unified gamepad has to carry data (an unpatched InputPlumber
/// sends only zeros) before the pad is given back to InputPlumber's defaults.
const DATA_TIMEOUT: Duration = Duration::from_secs(3);
const RESCAN: Duration = Duration::from_secs(2);

struct Retry {
    at: Instant,
    tries: u32,
}

struct Pairing {
    composite: String,
    before: HashSet<PathBuf>,
    deadline: Instant,
}

struct Engine {
    mode: Mode,
    players: Vec<Player>,
    /// Composites given back to InputPlumber: retried a few times, then left
    /// alone until they go away.
    released: HashMap<String, Retry>,
    /// When each composite was first seen.
    seen: HashMap<String, Instant>,
    pairing: Option<Pairing>,
    next_id: u32,
    server: shell::Server,
    available: bool,
    plumber_owner: Option<String>,
    last_scan: Instant,
    /// The shared virtual keyboard and mouse, and what they hold.
    keyboard: Option<uinput::Device>,
    keys_shown: HashSet<u16>,
    mouse: Option<uinput::Device>,
    mouse_shown: u16,
    /// The game's layout (the shell sends it), for every pad.
    layout: serde_json::Value,
}

fn main() {
    let mut args = std::env::args().skip(1);
    let mut socket = PathBuf::from("/run/mudos-input/shell.sock");
    let mut cgroups = vec!["/system.slice/mudos-session.service".to_owned()];
    while let Some(a) = args.next() {
        match a.as_str() {
            "--release" => {
                release_all();
                return;
            }
            "--socket" => socket = args.next().map(PathBuf::from).unwrap_or(socket),
            "--allow-cgroup" => cgroups.extend(args.next()),
            _ => {
                eprintln!("usage: mudos-inputd [--socket PATH] [--allow-cgroup CGROUP]... | --release");
                std::process::exit(2);
            }
        }
    }
    unsafe {
        libc::signal(libc::SIGTERM, on_signal as extern "C" fn(libc::c_int) as libc::sighandler_t);
        libc::signal(libc::SIGINT, on_signal as extern "C" fn(libc::c_int) as libc::sighandler_t);
        libc::signal(libc::SIGPIPE, libc::SIG_IGN);
    }
    let server = match shell::Server::bind(&socket, cgroups) {
        Ok(s) => s,
        Err(e) => {
            eprintln!("mudos-inputd: cannot listen on {}: {e}", socket.display());
            std::process::exit(1);
        }
    };
    let mut engine = Engine {
        mode: Mode::Shell,
        players: Vec::new(),
        released: HashMap::new(),
        seen: HashMap::new(),
        pairing: None,
        next_id: 1,
        server,
        available: false,
        plumber_owner: None,
        last_scan: Instant::now() - RESCAN,
        keyboard: None,
        keys_shown: HashSet::new(),
        mouse: None,
        mouse_shown: 0,
        layout: serde_json::Value::Null,
    };
    eprintln!("mudos-inputd: listening on {}", socket.display());
    while !STOP.load(Ordering::SeqCst) {
        engine.step();
    }
    eprintln!("mudos-inputd: stopping; giving the pads back to InputPlumber");
    let composites: Vec<String> = engine.players.iter().map(|p| p.composite.clone()).collect();
    drop(engine);
    for c in composites {
        let _ = plumber::set_targets(&c, plumber::RELEASED_TARGETS);
    }
}

fn release_all() {
    for c in plumber::composites() {
        match plumber::set_targets(&c, plumber::RELEASED_TARGETS) {
            Ok(()) => eprintln!("mudos-inputd: released {c}"),
            Err(e) => eprintln!("mudos-inputd: could not release {c}: {e}"),
        }
    }
}

impl Engine {
    fn step(&mut self) {
        let now = Instant::now();
        if now.duration_since(self.last_scan) >= RESCAN {
            self.last_scan = now;
            self.scan();
        }
        self.advance_pairing(now);

        let mut fds: Vec<libc::pollfd> = Vec::new();
        let poll = |fd| libc::pollfd { fd, events: libc::POLLIN, revents: 0 };
        fds.push(poll(self.server.fd()));
        let clients = self.server.client_fds();
        fds.extend(clients.iter().map(|fd| poll(*fd)));
        for p in &self.players {
            fds.push(poll(p.dev.fd()));
            fds.push(poll(p.pad.dev.fd()));
        }
        // In game mode the layout plays between reports too (8 ms).
        let timeout = if self.mode == Mode::Game && !self.players.is_empty() { 8 }
                      else if self.pairing.is_some() { 50 } else { 250 };
        let n = unsafe { libc::poll(fds.as_mut_ptr(), fds.len() as libc::nfds_t, timeout) };
        if n < 0 {
            return; // EINTR: a signal; the loop checks STOP
        }

        if fds[0].revents != 0 {
            for index in self.server.accept() {
                self.greet(index);
            }
        }
        if fds[1..1 + clients.len()].iter().any(|f| f.revents != 0) {
            for req in self.server.read() {
                self.handle(req);
            }
        }
        let base = 1 + clients.len();
        let mut gone = Vec::new();
        for (i, p) in self.players.iter_mut().enumerate() {
            let (input, ff) = (fds[base + 2 * i].revents, fds[base + 2 * i + 1].revents);
            if input & (libc::POLLERR | libc::POLLHUP) != 0 {
                gone.push(i);
                continue;
            }
            if input != 0 {
                match p.dev.read() {
                    Ok(Some(state)) => {
                        for e in p.update(state, self.mode, now) {
                            self.server.broadcast(&e);
                        }
                    }
                    Ok(None) => {}
                    Err(_) => gone.push(i),
                }
            }
            if ff != 0 {
                p.force_feedback();
            }
            if input == 0 && self.mode == Mode::Game {
                p.play_frame(now);
            }
            p.tick(now);
            for e in p.take_events() {
                self.server.broadcast(&e);
            }
        }
        self.sync_outputs();
        // Reset retry state only once a player actually delivers input data,
        // so a broken/unpatched unified gamepad backs off instead of looping.
        for p in &self.players {
            clear_retry_if_seen(&mut self.released, &p.composite, p.dev.seen_data);
        }
        // An unpatched InputPlumber's unified gamepad never carries data.
        let mut stale = Vec::new();
        for (i, p) in self.players.iter().enumerate() {
            if !p.dev.seen_data && now.duration_since(p.opened) > DATA_TIMEOUT && !gone.contains(&i) {
                eprintln!("mudos-inputd: {} ({}) sends no input: is InputPlumber patched? giving it back",
                          p.name, p.composite);
                stale.push(p.composite.clone());
                gone.push(i);
            }
        }
        if !gone.is_empty() {
            gone.sort_unstable();
            gone.dedup();
            for i in gone.into_iter().rev() {
                let p = self.players.remove(i);
                eprintln!("mudos-inputd: {} gone", p.name);
            }
            self.publish();
        }
        for composite in stale {
            self.give_back(composite, now);
        }
        self.server.flush();
    }

    /// Hand a composite back to InputPlumber's own targets, to be asked for
    /// again later (a few times: an unpatched InputPlumber never pairs).
    fn give_back(&mut self, composite: String, now: Instant) {
        let _ = plumber::set_targets(&composite, plumber::RELEASED_TARGETS);
        let retry = next_retry(self.released.get(&composite), now);
        if retry.tries < RETRY_TRIES {
            eprintln!("mudos-inputd: will ask for {composite} again in {}s", (RETRY_FIRST * (1 << (retry.tries - 1))).as_secs());
        }
        self.released.insert(composite, retry);
    }

    /// Find composites to pair, and forget ones that went away.
    fn scan(&mut self) {
        let owner = plumber::owner();
        let up = owner.is_some();
        if owner != self.plumber_owner {
            let restarted = self.plumber_owner.is_some() && up;
            self.plumber_owner = owner;
            self.available = up;
            self.released.clear();
            self.seen.clear();
            if restarted {
                eprintln!("mudos-inputd: InputPlumber restarted; re-claiming controllers");
                self.pairing = None;
                self.players.clear();
            }
            if up {
                if let Err(e) = plumber::manage_all(true) {
                    eprintln!("mudos-inputd: InputPlumber refused to manage every pad: {e}");
                }
            }
            self.publish();
        }
        if !up {
            return;
        }
        let present: HashSet<String> = plumber::composites()
            .into_iter()
            .filter(|c| has_live_sources(plumber::source_paths_opt(c).as_deref()))
            .collect();
        if self.players.is_empty() && present.is_empty() && plumber::manage_all_enabled() == Some(false) {
            if let Err(e) = plumber::manage_all(true) {
                eprintln!("mudos-inputd: InputPlumber refused to re-enable ManageAllDevices: {e}");
            }
        }
        let now = Instant::now();
        self.released.retain(|c, _| present.contains(c));
        self.seen.retain(|c, _| present.contains(c));
        for c in &present {
            self.seen.entry(c.clone()).or_insert(now);
        }
        if self.pairing.as_ref().is_some_and(|p| !present.contains(&p.composite)) {
            self.pairing = None;
        }
        let before = self.players.len();
        self.players.retain(|p| {
            if present.contains(&p.composite) {
                true
            } else {
                eprintln!("mudos-inputd: {} ({}) gone (no source devices)", p.name, p.composite);
                false
            }
        });
        if self.players.len() != before {
            self.publish();
        }
        if self.pairing.is_some() {
            return;
        }
        let paired: HashSet<&String> = self.players.iter().map(|p| &p.composite).collect();
        let ready = |c: &String| {
            now.duration_since(self.seen[c]) >= SETTLE
                && self.released.get(c).is_none_or(|r| {
                    r.tries < RETRY_TRIES && now >= r.at && self.mode == Mode::Shell
                })
        };
        let next = present.iter().filter(|c| !paired.contains(c) && ready(c)).min().cloned();
        if let Some(composite) = next {
            self.start_pairing(composite);
        }
    }

    /// Give a composite a fresh unified gamepad (and nothing else), and wait
    /// for its hidraw node to appear: the one that was not there before.
    fn start_pairing(&mut self, composite: String) {
        // Stop any unified gamepad it already has, so the new one is told apart.
        let _ = plumber::set_targets(&composite, &["null"]);
        std::thread::sleep(Duration::from_millis(200));
        let before: HashSet<PathBuf> = ucis::present().into_iter().collect();
        if let Err(e) = plumber::set_targets(&composite, &["unified-gamepad"]) {
            eprintln!("mudos-inputd: cannot take {composite}: {e}");
            self.give_back(composite, Instant::now());
            return;
        }
        self.pairing = Some(Pairing { composite, before, deadline: Instant::now() + PAIR_TIMEOUT });
    }

    fn advance_pairing(&mut self, now: Instant) {
        let Some(pairing) = &self.pairing else { return };
        let mine: HashSet<PathBuf> = self.players.iter().map(|p| p.dev.path.clone()).collect();
        let new = ucis::present().into_iter().find(|p| !pairing.before.contains(p) && !mine.contains(p));
        let Some(path) = new else {
            if now >= pairing.deadline {
                eprintln!("mudos-inputd: no unified gamepad appeared for {}: giving it back", pairing.composite);
                let composite = pairing.composite.clone();
                self.pairing = None;
                self.give_back(composite, now);
            }
            return;
        };
        let composite = self.pairing.take().map(|p| p.composite).unwrap_or_default();
        // udev may still be applying the node's owner: retry briefly.
        let mut opened = Err(std::io::Error::other("not tried"));
        for _ in 0..20 {
            opened = ucis::Device::open(&path);
            if opened.is_ok() {
                break;
            }
            std::thread::sleep(Duration::from_millis(50));
        }
        let dev = match opened {
            Ok(d) => d,
            Err(e) => {
                eprintln!("mudos-inputd: cannot open {} for {composite}: {e}", path.display());
                self.give_back(composite, Instant::now());
                return;
            }
        };
        let pad = match uinput::Pad::create(self.players.len()) {
            Ok(p) => p,
            Err(e) => {
                eprintln!("mudos-inputd: cannot make a virtual pad: {e}");
                self.give_back(composite, Instant::now());
                return;
            }
        };
        let name = plumber::name(&composite);
        let ids = plumber::ids(&composite);
        let style = plumber::style(ids.map(|i| i.0));
        eprintln!("mudos-inputd: {name} ({composite}) is player {} via {}: {} touchpads, gyro {}, {} paddles",
                  self.players.len() + 1, path.display(), dev.layout.touchpads, dev.layout.has_gyro, dev.layout.paddles);
        let id = self.next_id;
        self.next_id += 1;
        self.players.push(Player {
            id,
            address: plumber::address(&composite),
            composite,
            name,
            style,
            sdl_type: ids.and_then(plumber::sdl_type),
            dev,
            pad,
            state: Default::default(),
            shown: Default::default(),
            suppressed: 0,
            rumble_until: None,
            opened: Instant::now(),
            play: layout::Player::new(layout::Layout::parse(&self.layout)),
            keys: HashSet::new(),
            mouse_buttons: 0,
            mouse: (0, 0),
            wheel: 0,
            events: Vec::new(),
            tap: None,
        });
        self.publish();
    }

    fn handle(&mut self, req: shell::Request) {
        match req {
            shell::Request::Mode(m) => {
                let Some(mode) = Mode::parse(&m) else { return };
                if mode == self.mode {
                    return;
                }
                self.mode = mode;
                for p in &mut self.players {
                    p.set_mode(mode, Instant::now());
                }
                self.sync_outputs();
                self.server.broadcast(&json!({"t": "mode", "mode": mode.name()}));
            }
            shell::Request::Layout(v) => {
                let parsed = layout::Layout::parse(&v);
                self.layout = v;
                for p in &mut self.players {
                    p.set_layout(parsed.clone(), self.mode, Instant::now());
                }
                self.sync_outputs();
            }
            shell::Request::Rumble(ms, id) => {
                let mut shook = false;
                for p in self.players.iter_mut().filter(|p| id.is_none_or(|i| i == p.id)) {
                    shook |= p.rumble_for(ms);
                }
                if let Some(id) = id {
                    self.server.broadcast(&json!({"t": "rumbled", "id": id, "ok": shook}));
                }
            }
            shell::Request::Tap(names, ms) => {
                let buttons = engine::game_buttons(&names);
                if let Some(p) = self.players.first_mut() {
                    p.tap(buttons, ms, self.mode, Instant::now());
                }
            }
            shell::Request::Haptic { side, strong } => {
                for p in &mut self.players {
                    if p.dev.layout.touchpads > 0 {
                        let _ = if strong { p.dev.pulse(side, 5000, 10000, 1) } else { p.dev.pulse(side, 1500, 10000, 1) };
                    }
                }
            }
        }
    }

    fn pads_message(&self) -> serde_json::Value {
        let pads: Vec<_> = self.players.iter().enumerate().map(|(i, p)| p.describe(i)).collect();
        json!({"t": "pads", "available": self.available, "mode": self.mode.name(), "pads": pads})
    }

    fn publish(&mut self) {
        let m = self.pads_message();
        self.server.broadcast(&m);
        // For the launcher (any user may read it): what each player's pad
        // really is, so a game's prompts match it (SDL_GAMECONTROLLERTYPE).
        if let Some(dir) = self.server.dir() {
            let pads: Vec<_> = self.players.iter().enumerate()
                .map(|(i, p)| json!({"player": i, "style": p.style, "sdlType": p.sdl_type}))
                .collect();
            let tmp = dir.join(".pads.json");
            if std::fs::write(&tmp, json!({"pads": pads}).to_string()).is_ok() {
                let _ = std::fs::rename(&tmp, dir.join("pads.json"));
            }
        }
    }

    fn greet(&mut self, index: usize) {
        let m = self.pads_message();
        self.server.send_to(index, &m);
        // A new shell has not set a mode yet: hold the games' pads until it does.
        if self.mode != Mode::Shell {
            self.mode = Mode::Shell;
            for p in &mut self.players {
                p.set_mode(Mode::Shell, Instant::now());
            }
        }
    }
}

impl Engine {
    /// The shared keyboard and mouse: what every pad's layout holds, and the
    /// keys a pad's composite carries itself (a handheld's volume keys, in
    /// every mode).
    fn sync_outputs(&mut self) {
        let mut keys: HashSet<u16> = HashSet::new();
        let mut buttons = 0u16;
        let (mut dx, mut dy, mut wheel) = (0, 0, 0);
        for p in &mut self.players {
            keys.extend(p.keys.iter().copied());
            keys.extend((1u16..=248).filter(|c| p.state.key(*c) && !engine::SHELL_KEYS.iter().any(|(k, _)| k == c)));
            buttons |= p.mouse_buttons;
            dx += std::mem::take(&mut p.mouse.0);
            dy += std::mem::take(&mut p.mouse.1);
            wheel += std::mem::take(&mut p.wheel);
        }
        if keys != self.keys_shown {
            if let Some(dev) = device(&mut self.keyboard, uinput::keyboard, "keyboard") {
                for k in self.keys_shown.difference(&keys) {
                    dev.event(uinput::EV_KEY, *k, 0);
                }
                for k in keys.difference(&self.keys_shown) {
                    dev.event(uinput::EV_KEY, *k, 1);
                }
                let _ = dev.frame();
            }
            self.keys_shown = keys;
        }
        if buttons != self.mouse_shown || dx != 0 || dy != 0 || wheel != 0 {
            if let Some(dev) = device(&mut self.mouse, uinput::mouse, "mouse") {
                const CODES: [(u16, u16); 5] = [(0, uinput::BTN_LEFT), (1, uinput::BTN_MIDDLE), (2, uinput::BTN_RIGHT),
                                                (7, uinput::BTN_SIDE), (8, uinput::BTN_EXTRA)];
                for (bit, code) in CODES {
                    let (was, now) = (self.mouse_shown >> bit & 1, buttons >> bit & 1);
                    if was != now {
                        dev.event(uinput::EV_KEY, code, now as i32);
                    }
                }
                if dx != 0 { dev.event(uinput::EV_REL, uinput::REL_X, dx) }
                if dy != 0 { dev.event(uinput::EV_REL, uinput::REL_Y, dy) }
                if wheel != 0 { dev.event(uinput::EV_REL, uinput::REL_WHEEL, wheel) }
                let _ = dev.frame();
            }
            self.mouse_shown = buttons;
        }
    }
}

fn has_live_sources(sources: Option<&[String]>) -> bool {
    // Keep composites when D-Bus failed transiently (None), and drop zombie
    // composites whose SourceDevicePaths explicitly became empty (Some([])).
    sources.is_none_or(|s| !s.is_empty())
}

fn next_retry(prev: Option<&Retry>, now: Instant) -> Retry {
    let tries = prev.map_or(0, |r| r.tries) + 1;
    Retry { at: now + RETRY_FIRST * (1 << (tries - 1)), tries }
}

fn clear_retry_if_seen(released: &mut HashMap<String, Retry>, composite: &str, seen_data: bool) {
    if seen_data {
        released.remove(composite);
    }
}

/// A shared device, made the first time it is needed.
fn device<'a>(slot: &'a mut Option<uinput::Device>, make: fn() -> std::io::Result<uinput::Device>,
              what: &str) -> Option<&'a mut uinput::Device> {
    if slot.is_none() {
        match make() {
            Ok(dev) => *slot = Some(dev),
            Err(e) => {
                eprintln!("mudos-inputd: cannot make the virtual {what}: {e}");
                return None;
            }
        }
    }
    slot.as_mut()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn retry_backs_off_until_data_seen() {
        let t0 = Instant::now();
        let mut released: HashMap<String, Retry> = HashMap::new();
        let key = "/org/shadowblip/InputPlumber/CompositeDevice0";

        let r1 = next_retry(released.get(key), t0);
        assert_eq!(r1.tries, 1);
        assert_eq!(r1.at.duration_since(t0), RETRY_FIRST);
        released.insert(key.to_owned(), r1);

        // Opening the hidraw node without data must not clear retry state.
        clear_retry_if_seen(&mut released, key, false);
        assert_eq!(released[key].tries, 1);

        let r2 = next_retry(released.get(key), t0);
        assert_eq!(r2.tries, 2);
        assert_eq!(r2.at.duration_since(t0), RETRY_FIRST * 2);
        released.insert(key.to_owned(), r2);

        // Once actual input data arrives, retry state clears cleanly.
        clear_retry_if_seen(&mut released, key, true);
        assert!(!released.contains_key(key));
    }

    #[test]
    fn empty_source_devices_mark_composite_dead() {
        assert!(!has_live_sources(Some(&[])));
        assert!(has_live_sources(Some(&["/dev/input/event8".to_owned()])));
        assert!(has_live_sources(None));
    }
}
