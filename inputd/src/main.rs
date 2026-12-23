//! mudos-inputd: Mudos's input engine (docs/input-engine.md).
//!
//!   mudos-inputd [--socket PATH] [--allow-cgroup CGROUP]...
//!   mudos-inputd --release      give every pad back to InputPlumber's defaults

mod engine;
mod plumber;
mod shell;
mod ucis;
#[allow(dead_code)] // the mouse and its codes: for layouts (Phase B)
mod uinput;

use std::collections::HashSet;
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
const PAIR_TIMEOUT: Duration = Duration::from_secs(4);
/// How long a new unified gamepad has to carry data (an unpatched InputPlumber
/// sends only zeros) before the pad is given back to InputPlumber's defaults.
const DATA_TIMEOUT: Duration = Duration::from_secs(3);
const RESCAN: Duration = Duration::from_secs(2);

struct Pairing {
    composite: String,
    before: HashSet<PathBuf>,
    deadline: Instant,
}

struct Engine {
    mode: Mode,
    players: Vec<Player>,
    /// Composites given back to InputPlumber (their unified gamepad sent
    /// nothing): left alone until they go away.
    released: HashSet<String>,
    pairing: Option<Pairing>,
    next_id: u32,
    server: shell::Server,
    available: bool,
    last_scan: Instant,
    keyboard: Option<uinput::Device>,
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
        released: HashSet::new(),
        pairing: None,
        next_id: 1,
        server,
        available: false,
        last_scan: Instant::now() - RESCAN,
        keyboard: None,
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
        let timeout = if self.pairing.is_some() { 50 } else { 250 };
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
                        for e in p.update(state, self.mode) {
                            self.server.broadcast(&e);
                        }
                        forward_keys(&mut self.keyboard, p);
                    }
                    Ok(None) => {}
                    Err(_) => gone.push(i),
                }
            }
            if ff != 0 {
                p.force_feedback();
            }
            p.tick(now);
        }
        // An unpatched InputPlumber's unified gamepad never carries data.
        for (i, p) in self.players.iter().enumerate() {
            if !p.dev.seen_data && now.duration_since(p.opened) > DATA_TIMEOUT && !gone.contains(&i) {
                eprintln!("mudos-inputd: {} ({}) sends no input: is InputPlumber patched? giving it back",
                          p.name, p.composite);
                let _ = plumber::set_targets(&p.composite, plumber::RELEASED_TARGETS);
                self.released.insert(p.composite.clone());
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
        self.server.flush();
    }

    /// Find composites to pair, and forget ones that went away.
    fn scan(&mut self) {
        let up = plumber::running();
        if up != self.available {
            self.available = up;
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
        let present: HashSet<String> = plumber::composites().into_iter().collect();
        self.released.retain(|c| present.contains(c));
        let before = self.players.len();
        self.players.retain(|p| present.contains(&p.composite));
        if self.players.len() != before {
            self.publish();
        }
        if self.pairing.is_some() {
            return;
        }
        let paired: HashSet<&String> = self.players.iter().map(|p| &p.composite).collect();
        let next = present.iter().filter(|c| !paired.contains(c) && !self.released.contains(*c)).min().cloned();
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
            let _ = plumber::set_targets(&composite, plumber::RELEASED_TARGETS);
            self.released.insert(composite);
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
                let _ = plumber::set_targets(&pairing.composite, plumber::RELEASED_TARGETS);
                self.released.insert(pairing.composite.clone());
                self.pairing = None;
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
                let _ = plumber::set_targets(&composite, plumber::RELEASED_TARGETS);
                self.released.insert(composite);
                return;
            }
        };
        let pad = match uinput::Pad::create(self.players.len()) {
            Ok(p) => p,
            Err(e) => {
                eprintln!("mudos-inputd: cannot make a virtual pad: {e}");
                let _ = plumber::set_targets(&composite, plumber::RELEASED_TARGETS);
                self.released.insert(composite);
                return;
            }
        };
        let name = plumber::name(&composite);
        let style = plumber::style(plumber::vendor(&composite));
        eprintln!("mudos-inputd: {name} ({composite}) is player {} via {}: {} touchpads, gyro {}, {} paddles",
                  self.players.len() + 1, path.display(), dev.layout.touchpads, dev.layout.has_gyro, dev.layout.paddles);
        let id = self.next_id;
        self.next_id += 1;
        self.players.push(Player {
            id,
            composite,
            name,
            style,
            dev,
            pad,
            state: Default::default(),
            shown: Default::default(),
            suppressed: 0,
            rumble_until: None,
            opened: Instant::now(),
            keys_shown: [0; 12],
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
                    p.set_mode(mode);
                }
                self.server.broadcast(&json!({"t": "mode", "mode": mode.name()}));
            }
            shell::Request::Rumble(ms) => {
                for p in &mut self.players {
                    p.rumble_for(ms);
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
    }

    fn greet(&mut self, index: usize) {
        let m = self.pads_message();
        self.server.send_to(index, &m);
        // A new shell has not set a mode yet: hold the games' pads until it does.
        if self.mode != Mode::Shell {
            self.mode = Mode::Shell;
            for p in &mut self.players {
                p.set_mode(Mode::Shell);
            }
        }
    }
}

/// Keys a pad's composite carries (a handheld's volume keys, say) go to the
/// engine's own virtual keyboard, in every mode.
fn forward_keys(keyboard: &mut Option<uinput::Device>, p: &mut Player) {
    if p.state.keys == p.keys_shown {
        return;
    }
    if keyboard.is_none() {
        match uinput::keyboard() {
            Ok(dev) => *keyboard = Some(dev),
            Err(e) => {
                eprintln!("mudos-inputd: cannot make the virtual keyboard: {e}");
                p.keys_shown = p.state.keys;
                return;
            }
        }
    }
    let Some(dev) = keyboard.as_mut() else { return };
    for code in 1u16..=248 {
        let was = p.keys_shown[code as usize / 64] & (1u64 << (code % 64)) != 0;
        let now = p.state.key(code);
        if was != now {
            dev.event(uinput::EV_KEY, code, now as i32);
        }
    }
    let _ = dev.frame();
    p.keys_shown = p.state.keys;
}
