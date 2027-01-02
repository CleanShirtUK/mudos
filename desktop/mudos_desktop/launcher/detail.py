"""Game detail dialog: launch, install/uninstall, PC ports, LSFG-VK, MangoHud, saves & metadata."""

from __future__ import annotations

from typing import Any, Callable

from gi.repository import Adw, GLib, Gtk

from ..artwork import load_texture
from ..daemon import DaemonClient
from ..feedback import Setting, press, under_way
from .cards import format_ago, format_bytes, format_duration, format_source
from .mods_dialog import ModsDialog

PERF_LEVELS = ["Use default", "Off", "FPS", "Compact", "Detailed", "Full"]
PERF_VALUES = ["default", 0, 1, 2, 3, 4]


class GameDetailDialog(Adw.Dialog):
    def __init__(
        self,
        daemon: DaemonClient,
        game: dict[str, Any],
        on_toast: Callable[[str], None],
        on_launch: Callable[[dict[str, Any]], None],
        jobs: list[dict[str, Any]] | None = None,
    ) -> None:
        super().__init__()
        self.on_launch = on_launch
        self._gone = False
        self._install_btn: Gtk.Button | None = None
        self._install_back: Callable[[], None] | None = None
        self.connect("closed", lambda *_: setattr(self, "_gone", True))
        self.daemon = daemon
        self.game = dict(game)
        self.game_id = str(game.get("id") or "")
        self.on_toast = on_toast
        self.ports: list[dict[str, Any]] = []
        self.set_title(str(game.get("title") or "Game"))
        self.set_content_width(720)
        self.set_content_height(660)

        root = Adw.ToolbarView()
        header = Adw.HeaderBar()
        self.fav_btn = Gtk.ToggleButton(
            icon_name="starred-symbolic" if self.game.get("favourite") else "non-starred-symbolic",
            active=bool(self.game.get("favourite")),
            tooltip_text="Toggle favourite",
        )
        self.fav_btn.connect("toggled", self._fav_icon)
        self._fav = Setting(self.fav_btn, "active", self._send_fav)
        self._fav.show(bool(self.game.get("favourite")))
        header.pack_end(self.fav_btn)
        root.add_top_bar(header)

        scroll = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER)
        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18,
                       margin_bottom=24)

        # Hero banner
        hero_ov = Gtk.Overlay()
        hero_ov.set_size_request(-1, 220)
        hero_pic = Gtk.Picture(content_fit=Gtk.ContentFit.COVER, can_shrink=True)
        hero_pic.set_size_request(-1, 220)
        hero_ov.set_child(hero_pic)
        scrim = Gtk.Box(hexpand=True, vexpand=True)
        scrim.add_css_class("mudos-hero-scrim")
        hero_ov.add_overlay(scrim)

        art = self.game.get("art") or {}
        hero_url = art.get("hero") or art.get("landscape") or art.get("cover") or ""
        if hero_url:
            load_texture(hero_url, lambda t: (hero_pic.set_paintable(t) if t else None) or False)

        hero_text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4,
                            valign=Gtk.Align.END, margin_start=24, margin_end=24, margin_bottom=14)
        src_lbl = Gtk.Label(label=format_source(self.game).upper(), xalign=0)
        src_lbl.add_css_class("caption-heading")
        src_lbl.add_css_class("accent")
        title_lbl = Gtk.Label(label=str(self.game.get("title") or ""), xalign=0, wrap=True)
        title_lbl.add_css_class("title-1")
        meta_parts = []
        if self.game.get("year"):
            meta_parts.append(str(self.game["year"]))
        if self.game.get("genres"):
            meta_parts.append(", ".join(self.game["genres"][:3]))
        if self.game.get("developer"):
            meta_parts.append(str(self.game["developer"]))
        compat = self.game.get("compat") or {}
        runs = []
        if compat.get("label"):
            clbl = str(compat.get("plain") or compat["label"])
            if compat.get("upstream"):
                clbl += f" ({compat['upstream']})"
            elif compat.get("deckLabel"):
                clbl += f", {compat['deckLabel']}"
            runs.append(clbl)
        # Its size: installed, or to download (when the store says).
        size = []
        away = ""
        if self.game.get("installed") and self.game.get("storageName") and self.game.get("storageId") not in ("", "internal", None):
            away = f"{self.game['storageName']}, disconnected" if self.game.get("driveDisconnected") else f"on {self.game['storageName']}"
        if self.game.get("installed") and self.game.get("installSize"):
            size.append(f"{format_bytes(self.game['installSize'])} {away or 'installed'}")
        elif not self.game.get("installed") and (self.game.get("downloadSize") or self.game.get("installSize")):
            size.append(format_bytes(self.game.get("downloadSize") or self.game["installSize"]) + " download")
        elif away:
            size.append(away[0].upper() + away[1:])
        if (self.game.get("playtime") or 0) >= 60:
            size.append(format_duration(self.game["playtime"]) + " played")
        if self.game.get("lastPlayed"):
            size.append("Last played " + format_ago(self.game["lastPlayed"]))
        # Lines of up to three facts, told apart by space alone (as on the console).
        lines = [line for line in (meta_parts, runs, size[:3]) if line]
        meta_lbl = Gtk.Label(label="\n".join("\u00a0\u00a0\u00a0 ".join(line) for line in lines), xalign=0, wrap=True)
        meta_lbl.add_css_class("dim-label")
        hero_text.append(src_lbl)
        hero_text.append(title_lbl)
        if lines:
            hero_text.append(meta_lbl)
        hero_ov.add_overlay(hero_text)
        body.append(hero_ov)

        inner = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16,
                        margin_start=24, margin_end=24)

        # Primary action buttons
        actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        installed = bool(self.game.get("installed"))
        if installed:
            play_btn = Gtk.Button(label="Play")
            play_btn.add_css_class("suggested-action")
            play_btn.add_css_class("pill")
            play_btn.connect("clicked", lambda *_: self._launch())
            play_btn.set_sensitive(not bool(self.game.get("unsupported")))
            play_btn.set_tooltip_text(self.game.get("unsupported") or None)
            actions.append(play_btn)

            if not self.game.get("managedInstall"):
                uninst_btn = Gtk.Button(label="Uninstall")
                uninst_btn.add_css_class("destructive-action")
                uninst_btn.add_css_class("pill")
                uninst_btn.connect("clicked", lambda b: self._uninstall(b))
                actions.append(uninst_btn)

            if not self.game.get("driveDisconnected") and not self.game.get("managedInstall"):
                move_btn = Gtk.Button(label="Move Drive…")
                move_btn.add_css_class("pill")
                move_btn.connect("clicked", lambda b: self._move_drive(b))
                actions.append(move_btn)
        else:
            inst_lbl = "Install"
            if sz := format_bytes(self.game.get("downloadSize") or 0):
                inst_lbl = f"Install ({sz})"
            inst_btn = Gtk.Button(label=inst_lbl)
            inst_btn.add_css_class("suggested-action")
            inst_btn.add_css_class("pill")
            inst_btn.connect("clicked", lambda *_: self._install())
            actions.append(inst_btn)
            self._install_btn = inst_btn
            if under_way(jobs, self.game_id):
                self._install_back = press(inst_btn, "Installing…")

        refresh_meta = Gtk.Button(label="Refresh Info")
        refresh_meta.add_css_class("pill")
        refresh_meta.connect("clicked", lambda b: self._refresh_meta(b))
        actions.append(refresh_meta)
        if self.game.get("provider") == "steam" and self.game.get("installedOwn", installed):
            # Shown once the store confirms the game has a Workshop (UAT DSK-12).
            workshop_btn = Gtk.Button(label="Steam Workshop", visible=False)
            workshop_btn.add_css_class("pill")
            workshop_btn.connect("clicked", self._open_workshop)
            actions.append(workshop_btn)
            self.daemon.call("steamDesktop.hasWorkshop", {"gameId": self.game_id},
                             lambda r, err: workshop_btn.set_visible(bool(r) and not err))
        if self.game.get("supportsMods") and not self.game.get("unsupported"):
            mods_btn = Gtk.Button(label="Mods")
            mods_btn.add_css_class("pill")
            mods_btn.connect("clicked", lambda *_: ModsDialog(self.daemon, self.game, self.on_toast).present(self))
            actions.append(mods_btn)
        inner.append(actions)

        # Description
        if desc := str(self.game.get("description") or "").strip():
            desc_lbl = Gtk.Label(label=desc, xalign=0, wrap=True)
            desc_lbl.add_css_class("body")
            inner.append(desc_lbl)

        # Per-game tuning group (LSFG-VK, Perf Overlay, Cloud Saves, Ports)
        self.tuning_group = Adw.PreferencesGroup(title="Game Options &amp; Enhancements")

        # Post-processing per-game selector
        self.fg_row = Adw.ComboRow(
            title="Post-processing",
            subtitle="Frame generation and scaling (MAKO / LSFG-VK); emulated games may run slower with it",
            model=Gtk.StringList.new(["Off", "On"]),
        )
        self._fg = Setting(self.fg_row, "selected", self._send_fg)
        self.tuning_group.add(self.fg_row)

        # MangoHud per-game selector
        self.perf_row = Adw.ComboRow(
            title="Performance Overlay (MangoHud)",
            subtitle="Override overlay detail view for this game",
            model=Gtk.StringList.new(PERF_LEVELS),
        )
        self._perf = Setting(self.perf_row, "selected", self._send_perf)
        self.tuning_group.add(self.perf_row)

        # Saves row
        self.saves_row = Adw.ActionRow(title="Cloud / Home Saves", subtitle="Checking…")
        self.sync_btn = Gtk.Button(label="Sync Now", valign=Gtk.Align.CENTER, sensitive=False)
        self.sync_btn.connect("clicked", lambda *_: self._sync_saves())
        self.saves_row.add_suffix(self.sync_btn)
        self.tuning_group.add(self.saves_row)

        inner.append(self.tuning_group)

        # Launch Options & Proton (F4 + F3)
        self.launch_group = Adw.PreferencesGroup(
            title="Proton &amp; Launch Options",
            description="Choose a Proton version (for PC games) and custom launch arguments or environment variables for any game.",
        )
        self._runner_ids: list[str] = [""]
        self.proton_row = Adw.ComboRow(
            title="Proton Version",
            subtitle="Use global default or pick a specific compatibility tool",
            model=Gtk.StringList.new(["Global Default"]),
            visible=self.game.get("provider") not in ("romm", "emulation", "kyty_ps5"),
        )
        self._proton = Setting(self.proton_row, "selected", self._send_proton)
        self.launch_group.add(self.proton_row)

        self.launch_args_row = Adw.EntryRow(title="Launch Arguments (flags or %command% wrapper)")
        save_args_btn = Gtk.Button(label="Save", valign=Gtk.Align.CENTER)
        save_args_btn.add_css_class("suggested-action")
        save_args_btn.connect("clicked", lambda b: self._save_launch_opts(b))
        self.launch_args_row.add_suffix(save_args_btn)
        self.launch_group.add(self.launch_args_row)

        self.env_row = Adw.EntryRow(title="Environment Variables (KEY=VALUE, space-separated)")
        self.launch_group.add(self.env_row)

        # Common Runner Toggles (F3)
        self._toggles: dict = {}
        self._toggle_defaults: dict = {}    # what each does when nobody has set it
        self.wayland_row = Adw.SwitchRow(title="Native Wayland (PROTON_ENABLE_WAYLAND=1)",
                                         visible=self.proton_row.get_visible())
        self.hdr_row = Adw.SwitchRow(title="HDR Output (PROTON_ENABLE_HDR=1)",
                                     visible=self.proton_row.get_visible())
        self.gamemode_row = Adw.SwitchRow(title="GameMode (gamemoderun)",
                                          visible=self.proton_row.get_visible())
        self._toggle_rows: dict[str, Setting] = {}
        for key, sw in (("wayland", self.wayland_row), ("hdr", self.hdr_row), ("gamemode", self.gamemode_row)):
            self._toggle_rows[key] = Setting(sw, "active", lambda on, done, k=key: self._send_toggle(k, on, done))
            self.launch_group.add(sw)

        self.recommended_row = Adw.ActionRow(title="Recommended Tuning", subtitle="", visible=False)
        rec_btn = Gtk.Button(label="Apply Preset", valign=Gtk.Align.CENTER)
        rec_btn.add_css_class("suggested-action")
        rec_btn.connect("clicked", lambda b: self._apply_recommended_tuning(b))
        self.recommended_row.add_suffix(rec_btn)
        self.launch_group.add(self.recommended_row)

        inner.append(self.launch_group)

        # Ports / Recomps group (populated asynchronously if any apply)
        self.ports_group = Adw.PreferencesGroup(title="Native Ports &amp; Recompilations", visible=False)
        inner.append(self.ports_group)

        body.append(inner)
        scroll.set_child(body)
        root.set_content(scroll)
        self.set_child(root)

        self._load_extras()

    def _load_extras(self) -> None:
        self.daemon.call("framegen.game", {"gameId": self.game_id}, self._on_fg_loaded)
        self.daemon.call("perfoverlay.game", {"gameId": self.game_id}, self._on_perf_loaded)
        self.daemon.call("saves.status", {"gameId": self.game_id}, self._on_saves_loaded)
        self.daemon.call("ports.forGame", {"gameId": self.game_id}, self._on_ports_loaded)
        self.daemon.call("runners.game", {"gameId": self.game_id}, self._on_runner_loaded)
        self.daemon.call("tuning.forGame", {"gameId": self.game_id}, self._on_tuning_loaded)

    def _on_fg_loaded(self, r, err) -> None:
        if err or not r:
            return
        # Per game only (B34): "default", from the console-wide setting, is off.
        self._fg.show(1 if r.get("enabled") else 0)
        if r.get("reason"):
            self.fg_row.set_subtitle(r["reason"])

    def _send_fg(self, idx: int, answered) -> None:
        mode = ("off", "on")[idx]
        self.daemon.call("framegen.setGame", {"gameId": self.game_id, "mode": mode},
                         lambda r, err: (answered(err), self.on_toast(err or f"Frame generation: {mode}")))

    def _on_perf_loaded(self, r, err) -> None:
        if err or not r:
            return
        lvl = r.get("level", "default")
        idx = PERF_VALUES.index(lvl) if lvl in PERF_VALUES else 0
        self._perf.show(idx)

    def _send_perf(self, idx: int, answered) -> None:
        val = PERF_VALUES[idx]
        self.daemon.call("perfoverlay.setGame", {"gameId": self.game_id, "level": val},
                         lambda r, err: (answered(err), self.on_toast(err or "Performance overlay updated")))

    def _on_saves_loaded(self, r, err) -> None:
        if err or not r or not r.get("supported"):
            self.saves_row.set_subtitle("Not configured for this game")
            self.sync_btn.set_sensitive(False)
            return
        svc = r.get("serviceName") or "Cloud"
        st = str(r.get("state") or "")
        files = int(r.get("files") or 0)
        file_note = f", {files} file{'s' if files != 1 else ''}" if files > 0 else ""
        msg = str(r.get("message") or "").strip()
        if st == "conflict":
            self.saves_row.set_subtitle(f"Conflict with {svc}" + (f" — {msg}" if msg else ""))
        elif st == "error":
            self.saves_row.set_subtitle(f"Sync error ({svc})" + (f" — {msg}" if msg else ""))
        elif st == "empty":
            self.saves_row.set_subtitle(f"No saves backed up yet ({svc})")
        elif st == "unsynced":
            if r.get("syncedAt"):
                self.saves_row.set_subtitle(f"Unsynced changes ({svc}, last {format_ago(r['syncedAt'])})")
            else:
                self.saves_row.set_subtitle(f"Not synced yet ({svc})")
        elif st == "automatic":
            self.saves_row.set_subtitle(f"Managed automatically by {svc}")
        elif r.get("syncedAt"):
            self.saves_row.set_subtitle(f"Synced with {svc} {format_ago(r['syncedAt'])}{file_note}")
        elif st == "synced":
            self.saves_row.set_subtitle(f"Synced with {svc}{file_note}")
        else:
            self.saves_row.set_subtitle(f"Not synced yet ({svc})")
        self.sync_btn.set_sensitive(r.get("service") != "steam" and not r.get("automatic"))

    def _sync_saves(self) -> None:
        back = press(self.sync_btn, "Syncing…")
        self.daemon.call("saves.sync", {"gameId": self.game_id}, lambda r, err: (
            back(),
            self.on_toast(err or "Saves synced"),
            None if err else self._on_saves_loaded(r, err),   # a failed sync is not "not configured"
        ))

    def _on_ports_loaded(self, r, err) -> None:
        if err or not r:
            return
        self.ports = r
        self.ports_group.set_visible(True)
        for p in r:
            row = Adw.ActionRow(
                title=str(p.get("project") or p.get("slug")),
                subtitle="Installed — playable natively" if p.get("installed") else "Install native port/recomp using your copy",
            )
            btn = Gtk.Button(
                label="Use for Play" if p.get("installed") else "Install Port",
                valign=Gtk.Align.CENTER,
            )
            if p.get("installed"):
                gid = p["gameId"]
                btn.connect("clicked", lambda b, g=gid: self._port_call(
                    b, "Changing…", "library.setPlayWith", {"via": g}, "Play target updated"))
            else:
                slug = p["slug"]
                btn.add_css_class("suggested-action")
                btn.connect("clicked", lambda b, s=slug: self._port_call(
                    b, "Installing…", "ports.installFor", {"slug": s}, "Port install queued", stay=True))
            row.add_suffix(btn)
            self.ports_group.add(row)

    def _port_call(self, btn: Gtk.Button, words: str, method: str, params: dict, said: str, *, stay: bool = False) -> None:
        back = press(btn, words)

        def done(_r, err) -> None:
            self.on_toast(err or said)
            if err or not stay:      # an install under way keeps its words
                back()
        self.daemon.call(method, {"gameId": self.game_id, **params}, done)

    def _fav_icon(self, btn: Gtk.ToggleButton) -> None:
        btn.set_icon_name("starred-symbolic" if btn.get_active() else "non-starred-symbolic")

    def _send_fav(self, fav: bool, answered) -> None:
        self.daemon.call("library.setFavourite", {"gameId": self.game_id, "favourite": fav},
                         lambda _r, err: (answered(err), self.on_toast(err) if err else None))

    def _open_workshop(self, _button) -> None:
        def opened(_result, error):
            if error:
                self.on_toast(error)

        self.daemon.call("steamDesktop.openWorkshop", {"gameId": self.game_id}, opened)

    def _launch(self) -> None:
        self.on_launch(self.game)     # the window's banner shows it from here
        self.close()

    def _done(self) -> None:
        if not self._gone:
            self.close()

    def set_job(self, job: dict[str, Any]) -> None:
        """The game's install moved on while its page is open."""
        if self._install_btn is None or job.get("kind", "install") != "install":
            return
        state = job.get("state")
        if state in ("queued", "running"):
            if self._install_back is None:
                self._install_back = press(self._install_btn, "Installing…")
        elif state == "done":
            self._install_back = None
            self._install_btn.set_label("Installed")
            self._install_btn.set_sensitive(False)
        else:
            self._install_ready()

    def _install_ready(self) -> None:
        if self._install_back:
            self._install_back()
            self._install_back = None

    def _install(self) -> None:
        self._install_back = press(self._install_btn, "Installing…")

        # A Linux and a Windows version: the player says which, every time.
        def _on_builds(r, err):
            builds = [] if err else (r or {}).get("builds") or []
            if len(builds) < 2:
                self._choose_drive("")
                return
            names = {"linux": "Linux version", "windows": "Windows version"}
            dlg = Adw.AlertDialog(heading=f"Install {self.game.get('title')}", body="Install which version?")
            dlg.add_response("cancel", "Cancel")
            for b in reversed(builds):
                dlg.add_response(b, names.get(b, b))
            dlg.set_default_response((r or {}).get("chosen") or builds[0])
            dlg.set_close_response("cancel")
            dlg.connect("response", lambda _d, b: self._install_ready() if b == "cancel" else self._choose_drive(b))
            dlg.present(self)
        self.daemon.call("library.builds", {"gameId": self.game_id}, _on_builds)

    def _choose_drive(self, platform: str) -> None:
        def _on_storage(r, err):
            if err:
                self._install_failed(err)
                return
            ready = [d for d in (r or {}).get("drives", []) if d.get("ready")]
            if len(ready) > 1 and (r or {}).get("alwaysAsk", True):
                self._choose_drive_dialog(
                    title=f"Install {self.game.get('title')} to…",
                    drives=ready,
                    default_id=(r or {}).get("defaultId", "internal"),
                    on_pick=lambda sid: self._start_install(sid, platform),
                    on_cancel=self._install_ready,
                )
            else:
                self._start_install((r or {}).get("defaultId", "internal"), platform)
        self.daemon.call("storage.list", {}, _on_storage)

    def _start_install(self, storage_id: str, platform: str = "") -> None:
        def done(_r, err) -> None:
            if err:
                self._install_failed(err)
            else:
                self._install_started()
        self.daemon.call("library.install", {"gameId": self.game_id, "storageId": storage_id, "platform": platform}, done)

    def _install_started(self) -> None:
        self.on_toast(f"Installing {self.game.get('title')}…")
        self._done()

    def _install_failed(self, why: str) -> None:
        """No answer is not a no: the jobs say whether it started after all,
        and only then may Install be pressed again (never started twice)."""
        def jobs(r, err) -> None:
            if err:
                if not self._gone:
                    GLib.timeout_add(1000, lambda: self._install_failed(why) or False)
                    return
            elif under_way(r, self.game_id):
                self._install_started()
                return
            self.on_toast(why)
            self._install_ready()
        self.daemon.call("jobs.list", {}, jobs)

    def _move_drive(self, btn: Gtk.Button) -> None:
        back = press(btn, "Moving…")
        cur_sid = self.game.get("storageId") or "internal"
        def _on_storage(r, err):
            if err:
                self.on_toast(err)
                back()
                return
            others = [d for d in (r or {}).get("drives", []) if d.get("ready") and d.get("id") != cur_sid]
            if not others:
                back()
                self.on_toast("Add or connect another storage drive in Settings first")
                return
            self._choose_drive_dialog(
                title=f"Move {self.game.get('title')} to…",
                drives=others,
                default_id=others[0]["id"],
                on_pick=lambda sid: self.daemon.call(
                    "storage.moveGame", {"gameId": self.game_id, "targetStorageId": sid},
                    lambda _r, e: self._closing(e, f"Moving {self.game.get('title')}…", back)),
                on_cancel=back,
            )
        self.daemon.call("storage.list", {}, _on_storage)

    def _closing(self, err, said: str, back: Callable[[], None]) -> None:
        """The page closes once the work has begun; a failure keeps it open."""
        self.on_toast(err or said)
        if err:
            back()
        else:
            self._done()

    def _choose_drive_dialog(self, title: str, drives: list[dict], default_id: str, on_pick, on_cancel) -> None:
        dlg = Adw.AlertDialog(heading=title, body="Select a target storage location:")
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        chosen = {"id": default_id}
        first_btn = None
        for d in drives:
            label = f"{d.get('name')} — {format_bytes(d.get('free') or 0)} free"
            if d.get("default"):
                label += " (Default)"
            rb = Gtk.CheckButton(label=label)
            if first_btn is not None:
                rb.set_group(first_btn)
            else:
                first_btn = rb
            if d["id"] == default_id:
                rb.set_active(True)
            rb.connect("toggled", lambda b, sid=d["id"]: chosen.__setitem__("id", sid) if b.get_active() else None)
            box.append(rb)
        dlg.set_extra_child(box)
        dlg.add_response("cancel", "Cancel")
        dlg.add_response("ok", "Continue")
        dlg.set_response_appearance("ok", Adw.ResponseAppearance.SUGGESTED)
        dlg.connect("response", lambda _d, resp: on_pick(chosen["id"]) if resp == "ok" else on_cancel())
        dlg.present(self)

    def _uninstall(self, btn: Gtk.Button) -> None:
        back = press(btn, "Removing…")
        self.daemon.call("library.uninstall", {"gameId": self.game_id},
                         lambda r, err: self._closing(err, f"Removing {self.game.get('title')}…", back))

    def _refresh_meta(self, btn: Gtk.Button) -> None:
        back = press(btn, "Refreshing…")
        self.daemon.call("metadata.refresh", {"gameId": self.game_id},
                         lambda r, err: (back(), self.on_toast(err or "Looking up its info & artwork again…")))

    def _on_runner_loaded(self, r, err) -> None:
        if err or not r:
            return
        installed = r.get("installed") or []
        eff = r.get("effectiveProton") or {}
        labels = [f"Global Default ({eff.get('name', 'Auto')})"] + [x["name"] for x in installed]
        self._runner_ids = [""] + [x["id"] for x in installed]
        cur = r.get("proton") or ""
        idx = self._runner_ids.index(cur) if cur in self._runner_ids else 0
        self._proton.show(idx, model=Gtk.StringList.new(labels))
        self.launch_args_row.set_text(str(r.get("launchArgs") or ""))
        env_map = r.get("env") or {}
        self.env_row.set_text(" ".join(f"{k}={v}" for k, v in env_map.items()))
        self._toggles = dict(r.get("toggles") or {})
        self._toggle_defaults = dict(r.get("toggleDefaults") or {})
        for key, setting in self._toggle_rows.items():
            setting.show(bool(self._toggles.get(key, self._toggle_defaults.get(key))))

    def _send_proton(self, idx: int, answered) -> None:
        pid = self._runner_ids[idx] if idx < len(self._runner_ids) else ""
        self.daemon.call("runners.setGame", {"gameId": self.game_id, "proton": pid},
                         lambda _r, err: (answered(err),
                                          self.on_toast(err or (f"Proton set to {pid}" if pid else "Using global default Proton"))))

    def _send_toggle(self, key: str, active: bool, answered) -> None:
        def put(on: bool) -> None:
            if on == bool(self._toggle_defaults.get(key)):
                self._toggles.pop(key, None)
            else:
                self._toggles[key] = on

        def done(_r, err) -> None:
            answered(err)
            if err:     # the next one sent must not carry it
                put(self._toggle_rows[key].row.get_active())
                self.on_toast(err)
        put(active)
        self.daemon.call("runners.setGame", {"gameId": self.game_id, "toggles": dict(self._toggles)}, done)

    def _save_launch_opts(self, btn: Gtk.Button) -> None:
        back = press(btn, "Saving…")
        args = self.launch_args_row.get_text().strip()
        env_raw = self.env_row.get_text().strip()
        env_map = {}
        for tok in env_raw.split():
            if "=" in tok:
                k, v = tok.split("=", 1)
                if k.strip():
                    env_map[k.strip()] = v.strip()
        self.daemon.call("runners.setGame", {"gameId": self.game_id, "launchArgs": args, "env": env_map},
                         lambda _r, err: (back(), self.on_toast(err or "Launch options saved")))

    def _on_tuning_loaded(self, r, err) -> None:
        if err or not r:
            return
        rec = r.get("recommended") or {}
        if rec.get("label"):
            self.recommended_row.set_subtitle(rec["label"])
            self.recommended_row.set_visible(True)

    def _apply_recommended_tuning(self, btn: Gtk.Button) -> None:
        back = press(btn, "Applying…")
        self.daemon.call("tuning.applyRecommended", {"gameId": self.game_id},
                         lambda r, err: (back(), self.on_toast(err or "Recommended tuning applied"),
                                         self.daemon.call("runners.game", {"gameId": self.game_id}, self._on_runner_loaded)))
