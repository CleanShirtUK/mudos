//! The socket mudos-shell reads its input from (JSON lines both ways). Only
//! the shell may connect: a game runs as the same user, and must not read the
//! pads around the engine or switch its mode. A peer is told by its control
//! group, which anyone may read and no process can leave for a system
//! service's or a login session's: the shell runs in mudos-session.service
//! (or the logind session its PAM stack opens there), games in
//! mudos-game-*.scope under the user's manager. A session is accepted for
//! its own user only. (The peer's executable cannot be checked: another
//! user's /proc/PID/exe needs ptrace rights.)

use std::io::{self, ErrorKind, Read, Write};
use std::os::fd::{AsRawFd, RawFd};
use std::os::unix::net::{UnixListener, UnixStream};
use std::path::Path;

use serde_json::Value;

pub struct Client {
    stream: UnixStream,
    inbox: Vec<u8>,
    outbox: Vec<u8>,
}

pub struct Server {
    listener: UnixListener,
    pub clients: Vec<Client>,
    allowed: Vec<String>,
}

/// What the shell asked for.
#[derive(Debug, PartialEq)]
pub enum Request {
    Mode(String),
    /// The game's layout (layout.rs), or null for the pad itself.
    Layout(Value),
    /// How long, and which pad (none: every one).
    Rumble(u32, Option<u32>),
    Haptic { side: u8, strong: bool },
    /// Press these on the first player's game pad together, for so long (ms).
    Tap(Vec<String>, u32),
}

impl Server {
    pub fn bind(path: &Path, allowed: Vec<String>) -> io::Result<Server> {
        let _ = std::fs::remove_file(path);
        let listener = UnixListener::bind(path)?;
        listener.set_nonblocking(true)?;
        // The shell runs as the console user: let it connect; the peer check
        // below decides who may stay.
        std::fs::set_permissions(path, std::os::unix::fs::PermissionsExt::from_mode(0o666))?;
        Ok(Server { listener, clients: Vec::new(), allowed })
    }

    pub fn fd(&self) -> RawFd {
        self.listener.as_raw_fd()
    }

    /// The socket's directory (/run/mudos-input).
    pub fn dir(&self) -> Option<std::path::PathBuf> {
        self.listener.local_addr().ok()?.as_pathname()?.parent().map(Path::to_path_buf)
    }

    /// Take new connections from the shell; refuse anyone else.
    pub fn accept(&mut self) -> Vec<usize> {
        let mut new = Vec::new();
        while let Ok((stream, _)) = self.listener.accept() {
            match peer(&stream) {
                Some((cgroup, uid)) if allowed(&self.allowed, &cgroup) || own_session(&cgroup, uid) => {
                    let _ = stream.set_nonblocking(true);
                    eprintln!("mudos-inputd: shell connected ({cgroup})");
                    self.clients.push(Client { stream, inbox: Vec::new(), outbox: Vec::new() });
                    new.push(self.clients.len() - 1);
                }
                who => eprintln!("mudos-inputd: refused a connection from {}",
                                 who.map(|(c, u)| format!("uid {u} in {c}")).unwrap_or_else(|| "an unknown process".into())),
            }
        }
        new
    }

    /// Send a message to every shell connected.
    pub fn broadcast(&mut self, message: &Value) {
        let mut line = message.to_string().into_bytes();
        line.push(b'\n');
        for c in &mut self.clients {
            c.outbox.extend_from_slice(&line);
        }
    }

    pub fn send_to(&mut self, index: usize, message: &Value) {
        if let Some(c) = self.clients.get_mut(index) {
            c.outbox.extend_from_slice(message.to_string().as_bytes());
            c.outbox.push(b'\n');
        }
    }

    /// Write what is queued; drop shells that went away or stopped reading.
    pub fn flush(&mut self) {
        self.clients.retain_mut(|c| {
            while !c.outbox.is_empty() {
                match c.stream.write(&c.outbox) {
                    Ok(0) => return false,
                    Ok(n) => {
                        c.outbox.drain(..n);
                    }
                    Err(e) if e.kind() == ErrorKind::WouldBlock => break,
                    Err(e) if e.kind() == ErrorKind::Interrupted => {}
                    Err(_) => return false,
                }
            }
            // A shell more than 1 MiB behind is stuck: let it reconnect.
            c.outbox.len() < 1 << 20
        });
    }

    pub fn client_fds(&self) -> Vec<RawFd> {
        self.clients.iter().map(|c| c.stream.as_raw_fd()).collect()
    }

    /// Read what the shells sent.
    pub fn read(&mut self) -> Vec<Request> {
        let mut requests = Vec::new();
        self.clients.retain_mut(|c| {
            let mut buf = [0u8; 4096];
            loop {
                match c.stream.read(&mut buf) {
                    Ok(0) => {
                        eprintln!("mudos-inputd: shell disconnected");
                        return false;
                    }
                    Ok(n) => c.inbox.extend_from_slice(&buf[..n]),
                    Err(e) if e.kind() == ErrorKind::WouldBlock => break,
                    Err(e) if e.kind() == ErrorKind::Interrupted => {}
                    Err(_) => return false,
                }
            }
            while let Some(end) = c.inbox.iter().position(|b| *b == b'\n') {
                let line: Vec<u8> = c.inbox.drain(..=end).collect();
                if let Some(r) = parse(&line) {
                    requests.push(r);
                }
            }
            c.inbox.len() < 1 << 16
        });
        requests
    }
}

pub fn parse(line: &[u8]) -> Option<Request> {
    let v: Value = serde_json::from_slice(line).ok()?;
    match v.get("t")?.as_str()? {
        "mode" => Some(Request::Mode(v.get("mode")?.as_str()?.to_owned())),
        "layout" => Some(Request::Layout(v.get("layout").cloned().unwrap_or(Value::Null))),
        "rumble" => Some(Request::Rumble(v.get("ms")?.as_u64()?.min(5000) as u32,
                                         v.get("id").and_then(Value::as_u64).map(|i| i as u32))),
        "tap" => {
            let buttons: Vec<String> = v.get("buttons")?.as_array()?.iter()
                .filter_map(|b| b.as_str().map(str::to_owned)).take(4).collect();
            let ms = v.get("ms").and_then(Value::as_u64).unwrap_or(150).clamp(20, 1000) as u32;
            (!buttons.is_empty()).then_some(Request::Tap(buttons, ms))
        }
        "haptic" => Some(Request::Haptic {
            side: match v.get("side").and_then(Value::as_str).unwrap_or("both") {
                "right" => 0,
                "left" => 1,
                _ => 2,
            },
            strong: v.get("kind").and_then(Value::as_str) == Some("click"),
        }),
        _ => None,
    }
}

/// Is this control group (or one inside it) one of the allowed ones?
pub fn allowed(allowed: &[String], cgroup: &str) -> bool {
    allowed.iter().any(|a| cgroup == a || cgroup.strip_prefix(a.as_str()).is_some_and(|rest| rest.starts_with('/')))
}

/// A login session's own scope (the shell's, under mudos-session.service's
/// PAM stack), for the user it belongs to.
pub fn own_session(cgroup: &str, uid: u32) -> bool {
    let mut parts = cgroup.trim_start_matches('/').split('/');
    let slice = parts.next() == Some("user.slice");
    let user = parts.next() == Some(format!("user-{uid}.slice").as_str());
    let session = parts.next().is_some_and(|p| p.starts_with("session-") && p.ends_with(".scope"));
    slice && user && session && parts.next().is_none()
}

/// The peer's control group and user.
fn peer(stream: &UnixStream) -> Option<(String, u32)> {
    let mut cred = libc::ucred { pid: 0, uid: 0, gid: 0 };
    let mut len = std::mem::size_of::<libc::ucred>() as libc::socklen_t;
    let r = unsafe {
        libc::getsockopt(stream.as_raw_fd(), libc::SOL_SOCKET, libc::SO_PEERCRED,
                         &mut cred as *mut _ as *mut libc::c_void, &mut len)
    };
    if r != 0 || cred.pid <= 0 {
        return None;
    }
    // cgroup v2: a single "0::/path" line.
    let text = std::fs::read_to_string(format!("/proc/{}/cgroup", cred.pid)).ok()?;
    let cgroup = text.lines().find_map(|l| l.strip_prefix("0::").map(str::to_owned))?;
    Some((cgroup, cred.uid))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn parses_the_shells_requests() {
        assert_eq!(parse(br#"{"t":"mode","mode":"shell"}"#), Some(Request::Mode("shell".into())));
        assert_eq!(parse(br#"{"t":"rumble","ms":90000}"#), Some(Request::Rumble(5000, None)));
        assert_eq!(parse(br#"{"t":"rumble","ms":300,"id":2}"#), Some(Request::Rumble(300, Some(2))));
        assert_eq!(parse(br#"{"t":"haptic","side":"left","kind":"click"}"#),
                   Some(Request::Haptic { side: 1, strong: true }));
        assert_eq!(parse(br#"{"t":"haptic"}"#), Some(Request::Haptic { side: 2, strong: false }));
        assert_eq!(parse(b"nonsense"), None);
        assert_eq!(parse(br#"{"t":"tap","buttons":["select","start"],"ms":9000}"#),
                   Some(Request::Tap(vec!["select".into(), "start".into()], 1000)));
        assert_eq!(parse(br#"{"t":"tap","buttons":[]}"#), None);
        assert_eq!(parse(br#"{"t":"other"}"#), None);
    }

    #[test]
    fn only_the_session_may_connect() {
        let ok = vec!["/system.slice/mudos-session.service".to_owned()];
        assert!(allowed(&ok, "/system.slice/mudos-session.service"));
        assert!(allowed(&ok, "/system.slice/mudos-session.service/shell"));
        assert!(!allowed(&ok, "/system.slice/mudos-session.service-evil"));
        assert!(!allowed(&ok, "/user.slice/user-1000.slice/user@1000.service/app.slice/mudos-game-x.scope"));
    }

    #[test]
    fn a_login_session_for_its_own_user_only() {
        let session = "/user.slice/user-1000.slice/session-2.scope";
        assert!(own_session(session, 1000));
        assert!(!own_session(session, 1001));
        let game = "/user.slice/user-1000.slice/user@1000.service/app.slice/mudos-game-1.scope";
        assert!(!own_session(game, 1000));
        assert!(!own_session("/user.slice/user-1000.slice/session-2.scope/x", 1000));
    }
}
