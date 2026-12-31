"""Mudos OS Bootable USB Stick Creator view (works embedded in Launcher AND standalone)."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

from gi.repository import Adw, Gio, GLib, Gtk

from .. import install_paths
from ..daemon import DaemonClient
from ..guides import make_link_button
from .accounts import AccountsGroup
from .cancel import WRITER_CANCELLED, Cancelled, FlashCancellation
from .disks import UsbDrive, list_usb_drives, same_drive
from .releases import (
    BUILDS,
    CHANNELS,
    download_iso,
    fetch_latest_iso_asset,
    sweep_partial_downloads,
)

THEMES = [
    ("Neubrutalism (Default)", "neubrutalism"),
    ("Crossbar", "crossbar"),
    ("Blades", "blades"),
    ("Liquid", "liquid"),
    # Deferred for now: Aqua (aqua-glass), Teletext (teletext).
]


ADDRESS_CLEANED = "The sign-in inside the server address was left out"


def _find_iso_builder() -> Path | None:
    for p in (
        Path(__file__).resolve().parents[3] / "builds" / "build-iso.sh",
        Path("/opt/mudos/builds/build-iso.sh"),
        Path("/usr/lib/mudos/builds/build-iso.sh"),
    ):
        if p.is_file():
            return p
    return None


def _seed_builder():
    """Import shared `mudosd.seed.build_seed_payload` directly from the monorepo or installed daemon."""
    install_paths.add_daemon_to_path("seed")
    from mudosd.seed import build_seed_payload
    return build_seed_payload


def _find_usb_writer() -> Path | None:
    # This install's own writer first: never a stale --user copy (P2-3).
    return install_paths.usb_writer()


MAX_ACCOUNTS_BYTES = 8 << 20       # as the writer, the installer and the console


def write_private(path: Path, text: str) -> None:
    """The seed holds Wi-Fi and server passwords: created 0600, never
    readable by others for a moment as write_text then chmod left it
    under umask 022 (P2-36). An existing file is narrowed first."""
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as out:
            fd = -1
            out.write(text)
    finally:
        if fd >= 0:
            os.close(fd)


def plain_address(address: str) -> str:
    """A server's address without the name and password (user:pass@) or the
    query (?token=) that some people keep in it. Up to the last "@", as a
    password can have a "/" in it."""
    found = re.match(r"(?s)(\s*(?:[A-Za-z][A-Za-z0-9+.-]*://)?)(.*)", address)
    return found[1] + re.split(r"[?#]", found[2].rpartition("@")[2], maxsplit=1)[0]


def without_address_sign_ins(plain: dict[str, Any]) -> tuple[dict[str, Any], bool]:
    """A readable seed with its servers' addresses cleaned, and whether there
    was a sign-in in one."""
    out, found = dict(plain), False
    for section, field in (("romm", "url"), ("homesaves", "host")):
        old = str((out.get(section) or {}).get(field) or "")
        if old and (new := plain_address(old)) != old:
            out[section], found = {**out[section], field: new}, True
    return out, found


def plain_export(payload: dict[str, Any], *, wifi_password: bool) -> tuple[dict[str, Any], bool]:
    """The seed as "Save mudos-seed.json" writes it: a readable file, so no
    keys, tokens or passwords and no SSH key made for it, as on a stick
    without a PIN. The Wi-Fi password only when the player chose it. Also
    whether a server's address had a sign-in in it, which is taken out."""
    from mudosd.seed import strip_secrets
    out = strip_secrets(payload)
    if not wifi_password and (out.get("wifi") or {}).get("psk"):
        # The name alone would only make the installer try and fail to join.
        out["wifi"] = {"ssid": "", "psk": ""}
    return without_address_sign_ins(out)


def same_as(drive: UsbDrive | None, drives: list[UsbDrive]) -> int | None:
    """Where this same stick is in a newer list, if it still is."""
    if drive is None:
        return None
    return next((i for i, d in enumerate(drives)
                 if (d.path, d.serial, d.size_bytes) == (drive.path, drive.serial, drive.size_bytes)
                 # Without a serial number, a stick put in since is not known to be the same one.
                 and (d.serial or d.diskseq == drive.diskseq)), None)


class UsbCreatorView(Gtk.ScrolledWindow):
    def __init__(
        self,
        parent_win: Gtk.Window,
        daemon: DaemonClient | None,
        on_toast: Callable[[str], None],
    ) -> None:
        super().__init__(hscrollbar_policy=Gtk.PolicyType.NEVER)
        self.parent_win = parent_win
        self.daemon = daemon
        self.on_toast = on_toast
        self.selected_build: str = "pc"
        self.selected_channel: str = "main"
        self.local_iso: Path | None = None
        self.drives: list[UsbDrive] = []
        self._choose_again = False      # the chosen stick was unplugged
        self._last_chosen: UsbDrive | None = None
        self._flashing = False
        self._flash_cancel: FlashCancellation | None = None
        self._close_after_flash = False
        self._pin_dialog: Adw.Dialog | None = None
        self._stop_dialog: Adw.AlertDialog | None = None
        self._ra_token: str = ""
        self._hs_port: int = 22
        self._auto_imported = False
        # Downloads a crash or kill left half done (P2-43), in a thread: the
        # cache can be on a slow disk.
        threading.Thread(target=sweep_partial_downloads, name="mudos-iso-sweep", daemon=True).start()

        page = Adw.PreferencesPage()
        self.set_child(page)

        # ---- 1. Build Selection -------------------------------------------
        usb_asset = Path(__file__).resolve().parents[1] / "assets" / "usb-creator-mark.svg"
        if usb_asset.is_file():
            intro_grp = Adw.PreferencesGroup()
            intro_row = Adw.ActionRow(
                title="Mudos OS USB Stick Creator",
                subtitle="Choose an OS build, optionally pre-seed Wi-Fi and accounts, and write to a USB stick.",
            )
            usb_img = Gtk.Image.new_from_file(str(usb_asset))
            usb_img.set_pixel_size(36)
            intro_row.add_prefix(usb_img)
            intro_grp.add(intro_row)
            page.add(intro_grp)

        build_grp = Adw.PreferencesGroup(
            title="1. Choose Mudos OS Build",
            description="Select the hardware target for the bootable CachyOS-based Mudos installer USB.",
        )
        self._build_checks: dict[str, Gtk.CheckButton] = {}
        first_check: Gtk.CheckButton | None = None
        for spec in BUILDS:
            row = Adw.ActionRow(
                title=GLib.markup_escape_text(spec.name),
                subtitle=GLib.markup_escape_text(f"{spec.tagline}\n{spec.description}"),
            )
            chk = Gtk.CheckButton(valign=Gtk.Align.CENTER)
            if first_check is None:
                first_check = chk
                chk.set_active(True)
            else:
                chk.set_group(first_check)
            chk.connect("toggled", self._on_build_toggled, spec.id)
            row.add_prefix(chk)
            row.set_activatable_widget(chk)
            self._build_checks[spec.id] = chk
            build_grp.add(row)

        # Release channel selector (Main stable vs Dev pre-release)
        self.channel_combo = Adw.ComboRow(
            title="Release Channel",
            subtitle="Choose whether automatic downloads pull from Main (stable) or Dev (pre-release)",
            model=Gtk.StringList.new([label for label, _cid in CHANNELS]),
        )
        self.channel_combo.connect("notify::selected", self._on_channel_changed)
        build_grp.add(self.channel_combo)

        # ISO source row (Auto download vs local .iso)
        self.iso_row = Adw.ActionRow(
            title="OS Image Source",
            subtitle=self._auto_iso_subtitle(),
        )
        pick_iso_btn = Gtk.Button(label="Choose Local .iso…", valign=Gtk.Align.CENTER)
        pick_iso_btn.connect("clicked", lambda *_: self._pick_iso())
        clear_iso_btn = Gtk.Button(icon_name="edit-clear-symbolic", valign=Gtk.Align.CENTER,
                                   tooltip_text="Use latest GitHub Release ISO")
        clear_iso_btn.connect("clicked", lambda *_: self._clear_iso())
        iso_btns = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6, valign=Gtk.Align.CENTER)
        if shutil.which("mkarchiso") and _find_iso_builder() is not None:
            self.build_iso_btn = Gtk.Button(label="Build Local ISO", valign=Gtk.Align.CENTER,
                                            tooltip_text="Build a fresh ISO for the selected edition locally via archiso")
            self.build_iso_btn.connect("clicked", lambda *_: self._build_local_iso())
            iso_btns.append(self.build_iso_btn)
        iso_btns.append(pick_iso_btn)
        iso_btns.append(clear_iso_btn)
        self.iso_row.add_suffix(iso_btns)
        build_grp.add(self.iso_row)
        page.add(build_grp)

        # ---- 2. Portable Setup Keys & Seed Config -------------------------
        seed_grp = Adw.PreferencesGroup(
            title="2. Pre-Seed Keys &amp; Setup Info (Optional)",
            description="Keys and preferences written to the USB's MUDOS-SEED partition. With accounts "
                        "pre-seeded (section 3), the keys travel encrypted with them; Wi-Fi, time zone "
                        "and look stay readable so the installer runs unattended.",
        )
        if self.daemon is not None:
            import_row = Adw.ActionRow(
                title="Import from Mudos Desktop",
                subtitle="Pre-fill IGDB, SteamGridDB, RomM, RetroAchievements, Home Saves, and defaults from this PC",
            )
            imp_btn = Gtk.Button(label="Import Keys", valign=Gtk.Align.CENTER)
            imp_btn.add_css_class("suggested-action")
            imp_btn.connect("clicked", lambda *_: self._import_from_daemon())
            import_row.add_suffix(imp_btn)
            seed_grp.add(import_row)

        links_row = Adw.ActionRow(
            title="Need to create keys?",
            subtitle="Open the free API key pages directly in your browser.",
        )
        links_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6, valign=Gtk.Align.CENTER)
        links_box.append(make_link_button("sgdb", self.parent_win, label="SteamGridDB"))
        links_box.append(make_link_button("igdb", self.parent_win, label="IGDB / Twitch"))
        links_box.append(make_link_button("retroachievements", self.parent_win, label="RetroAchievements"))
        links_row.add_suffix(links_box)
        seed_grp.add(links_row)

        self.e_igdb_id = Adw.EntryRow(title="IGDB Client ID")
        self.e_igdb_secret = Adw.PasswordEntryRow(title="IGDB Client Secret (reused across all USBs)")
        self.e_sgdb = Adw.PasswordEntryRow(title="SteamGridDB API Key")
        self.e_romm_url = Adw.EntryRow(title="RomM Server URL (e.g. http://192.168.0.10:8080)")
        self.e_romm_token = Adw.PasswordEntryRow(title="RomM Client API Token (rmm_…)")
        self.e_ra_user = Adw.EntryRow(title="RetroAchievements Username")
        self.e_ra_key = Adw.PasswordEntryRow(title="RetroAchievements Web API Key")
        self.e_hs_host = Adw.EntryRow(title="Home Save Backup Host (SFTP)")
        self.e_hs_user = Adw.EntryRow(title="Home Save Backup Username")
        self.e_hs_path = Adw.EntryRow(title="Home Save Backup Remote Folder")
        self.e_wifi_ssid = Adw.EntryRow(title="Wi-Fi Network Name (SSID, optional)")
        self.e_wifi_psk = Adw.PasswordEntryRow(title="Wi-Fi Passphrase (optional)")

        self.c_theme = Adw.ComboRow(
            title="Default Theme",
            model=Gtk.StringList.new([t[0] for t in THEMES]),
        )
        self.c_perf = Adw.ComboRow(
            title="Default Performance Overlay",
            model=Gtk.StringList.new(["Off", "FPS", "Compact", "Detailed", "Full"]),
        )

        for w in (
            self.e_igdb_id, self.e_igdb_secret, self.e_sgdb,
            self.e_romm_url, self.e_romm_token,
            self.e_ra_user, self.e_ra_key,
            self.e_hs_host, self.e_hs_user, self.e_hs_path,
            self.e_wifi_ssid, self.e_wifi_psk,
            self.c_theme, self.c_perf,
        ):
            seed_grp.add(w)

        export_row = Adw.ActionRow(
            title="Export Seed File Only",
            subtitle="Save mudos-seed.json to disk (for testing or manual copying onto a MUDOS-SEED USB partition). "
                     "Anyone can read this file, so keys, tokens and sign-ins are left out",
        )
        exp_btn = Gtk.Button(label="Save mudos-seed.json…", valign=Gtk.Align.CENTER)
        exp_btn.connect("clicked", lambda *_: self._save_seed_only())
        export_row.add_suffix(exp_btn)
        seed_grp.add(export_row)
        page.add(seed_grp)

        # ---- 3. Accounts (PIN-encrypted mudos-accounts.enc) ---------------
        self.accounts = AccountsGroup(self.parent_win, self.on_toast)
        page.add(self.accounts)

        # ---- 4. Target USB Stick & Flash ----------------------------------
        usb_grp = Adw.PreferencesGroup(
            title="4. Select USB Stick &amp; Write",
            description="Only removable USB drives are shown. System/internal disks are automatically excluded.",
        )
        # Keep Refresh button in group header_suffix so it NEVER disables when no drive is attached (#8)
        refresh_btn = Gtk.Button(label="Refresh Drives", icon_name="view-refresh-symbolic",
                                 valign=Gtk.Align.CENTER, tooltip_text="Rescan USB drives")
        refresh_btn.connect("clicked", lambda *_: self.refresh_drives())
        usb_grp.set_header_suffix(refresh_btn)

        self.drive_combo = Adw.ComboRow(title="Target USB Drive")
        usb_grp.add(self.drive_combo)

        self.progress_row = Adw.ActionRow(
            title="Ready to create bootable Mudos USB",
            subtitle="Choose a USB drive and click Create Bootable USB.",
        )
        self.flash_btn = Gtk.Button(label="Create Bootable USB", valign=Gtk.Align.CENTER)
        self.flash_btn.add_css_class("suggested-action")
        self.flash_btn.add_css_class("pill")
        self.flash_btn.connect("clicked", lambda *_: self._confirm_flash())
        self.progress_row.add_suffix(self.flash_btn)
        self.cancel_btn = Gtk.Button(label="Cancel", valign=Gtk.Align.CENTER, visible=False)
        self.cancel_btn.set_tooltip_text("Stop creation. A USB write may leave an incomplete image.")
        self.cancel_btn.connect("clicked", lambda *_: self._cancel_flash())
        self.progress_row.add_suffix(self.cancel_btn)
        self.parent_win.connect("close-request", self._close_during_flash)
        # Runs only once no flash holds the window open (the handler above
        # stops the close while one does): the staging daemon and its
        # sign-ins go with the window (P1-18).
        self.parent_win.connect("close-request", lambda *_: (self.accounts.staging.wipe(), False)[1])
        usb_grp.add(self.progress_row)

        self.progress_bar = Gtk.ProgressBar(show_text=True, visible=False, margin_top=6, margin_bottom=6)
        usb_grp.add(self.progress_bar)
        page.add(usb_grp)

        # Auto-refresh drive list on live USB hotplug (#8)
        self._vol_monitor = Gio.VolumeMonitor.get()
        for sig in ("drive-connected", "drive-disconnected", "volume-added", "volume-removed"):
            self._vol_monitor.connect(sig, lambda *_: GLib.timeout_add(600, self._hotplug_refresh))

        self.refresh_drives()
        if self.daemon is not None and self.daemon.connected:
            self._import_from_daemon(silent=True)

    def _hotplug_refresh(self) -> bool:
        self.refresh_drives()
        return False

    def _build_local_iso(self) -> None:
        builder = _find_iso_builder()
        if not builder or self._flashing:
            return
        build_id = self.selected_build
        self._flashing = True
        self.flash_btn.set_sensitive(False)
        if hasattr(self, "build_iso_btn"):
            self.build_iso_btn.set_sensitive(False)

        def worker() -> None:
            try:
                self._set_progress(-1.0, f"Building local Mudos ({build_id}) ISO…", "Waiting for administrator authorization")
                pkexec = shutil.which("pkexec")
                out_dir = builder.parents[1] / "dist"
                cmd = ([pkexec] if pkexec and os.geteuid() != 0 else []) + [
                    str(builder), build_id, "--out", str(out_dir)
                ]
                proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
                assert proc.stdout is not None
                last = ""
                for line in proc.stdout:
                    s = line.strip()
                    if s:
                        last = s
                        self._set_progress(-1.0, f"Building local Mudos ({build_id}) ISO…", s[-100:])
                rc = proc.wait()
                if rc != 0:
                    raise RuntimeError(last or f"build-iso.sh exited with code {rc}")
                isos = sorted(out_dir.glob(f"mudos-{build_id}-*.iso"), key=lambda p: p.stat().st_mtime, reverse=True)
                if not isos:
                    raise RuntimeError(f"Build finished but no ISO found in {out_dir}")
                built = isos[0]

                def done() -> bool:
                    self._flashing = False
                    self.local_iso = built
                    self.iso_row.set_subtitle(f"Local ISO: {built}")
                    if hasattr(self, "build_iso_btn"):
                        self.build_iso_btn.set_sensitive(True)
                    self.flash_btn.set_sensitive(bool(self.drives))
                    self.progress_bar.set_fraction(1.0)
                    self.progress_bar.set_text("100%")
                    self.progress_row.set_title("Local ISO Built &amp; Selected!")
                    self.progress_row.set_subtitle(GLib.markup_escape_text(str(built)))
                    self.on_toast(f"Built {built.name}")
                    return False

                GLib.idle_add(done)
            except Exception as err:  # noqa: BLE001
                # Bound now: Python unbinds `err` when the except block ends,
                # before the idle callback runs.
                def fail(reason: str = str(err)) -> bool:
                    self._flashing = False
                    if hasattr(self, "build_iso_btn"):
                        self.build_iso_btn.set_sensitive(True)
                    self.flash_btn.set_sensitive(bool(self.drives))
                    self._finish_flash(False, reason)
                    return False

                GLib.idle_add(fail)

        threading.Thread(target=worker, name="mudos-local-iso", daemon=True).start()

    def _on_build_toggled(self, btn: Gtk.CheckButton, build_id: str) -> None:
        if btn.get_active():
            self.selected_build = build_id

    def _pick_iso(self) -> None:
        dlg = Gtk.FileDialog(title="Select Mudos OS .iso Image")
        f = Gtk.FileFilter()
        f.set_name("ISO Disk Images (*.iso)")
        f.add_pattern("*.iso")
        store = Gio.ListStore.new(Gtk.FileFilter)
        store.append(f)
        dlg.set_filters(store)

        def done(d, res) -> None:
            try:
                gf = d.open_finish(res)
            except Exception:  # noqa: BLE001
                return
            if gf and gf.get_path():
                self.local_iso = Path(gf.get_path())
                self.iso_row.set_subtitle(f"Local ISO: {self.local_iso}")

        dlg.open(self.parent_win, None, done)

    def _auto_iso_subtitle(self) -> str:
        label = next((lbl for lbl, cid in CHANNELS if cid == self.selected_channel), self.selected_channel)
        return f"Auto-download latest {label} GitHub Release ISO for the selected build"

    def _on_channel_changed(self, row: Adw.ComboRow, _pspec) -> None:
        idx = row.get_selected()
        if 0 <= idx < len(CHANNELS):
            self.selected_channel = CHANNELS[idx][1]
            if self.local_iso is None:
                self.iso_row.set_subtitle(self._auto_iso_subtitle())

    def _clear_iso(self) -> None:
        self.local_iso = None
        self.iso_row.set_subtitle(self._auto_iso_subtitle())

    def refresh_drives(self) -> None:
        """lsblk (up to 10 s) in a thread: run on GTK's, it froze the window
        at start, on every hotplug and on showing the tab (P2-35)."""
        self._drive_scan = getattr(self, "_drive_scan", 0) + 1
        scan = self._drive_scan
        if not self.drives:
            self.drive_combo.set_model(Gtk.StringList.new(["Looking for USB drives…"]))
            self.drive_combo.set_sensitive(False)
            self.flash_btn.set_sensitive(False)

        def worker() -> None:
            try:
                drives = list_usb_drives()
            except Exception:  # noqa: BLE001 - an empty list, as for no drive
                drives = []
            GLib.idle_add(self._show_drives, scan, drives)

        threading.Thread(target=worker, name="mudos-usb-drives", daemon=True).start()

    def _show_drives(self, scan: int, drives: list[UsbDrive]) -> bool:
        if scan != self._drive_scan:
            return False    # a newer scan is on its way
        # A stick plugged in or out reloads the list: the choice stays on the
        # same stick, and never moves to another one by itself.
        # Nor when every stick was out for a moment.
        self._last_chosen = chosen = self._chosen_drive() or self._last_chosen
        self._choose_again = bool(drives and chosen) and same_as(chosen, drives) is None
        self.drives = drives
        self._fill_drive_combo()
        if (keep := same_as(chosen, drives)) is not None:
            self.drive_combo.set_selected(keep)
        return False

    def _chosen_drive(self) -> UsbDrive | None:
        at = self.drive_combo.get_selected() - int(self._choose_again)
        return self.drives[at] if 0 <= at < len(self.drives) else None

    def _fill_drive_combo(self) -> None:
        if self.drives:
            # First in the list once the chosen stick is gone: the row cannot
            # show "nothing chosen" by itself.
            ask = ["Choose a USB drive"] if self._choose_again else []
            self.drive_combo.set_model(Gtk.StringList.new(ask + [d.label for d in self.drives]))
            self.drive_combo.set_sensitive(True)
            self.flash_btn.set_sensitive(not self._flashing)
        else:
            self.drive_combo.set_model(Gtk.StringList.new(["No removable USB drives detected — plug one in and refresh"]))
            self.drive_combo.set_sensitive(False)
            self.flash_btn.set_sensitive(False)

    def _import_from_daemon(self, *, silent: bool = False) -> None:
        if not self.daemon:
            return
        self.daemon.call("seed.export", {}, lambda r, err: self._apply_imported_seed(r, err, silent=silent))

    def ensure_auto_imported(self) -> None:
        if self.daemon and not self._auto_imported:
            self._auto_imported = True
            self._import_from_daemon(silent=True)

    def _apply_imported_seed(self, r: dict | None, err: str | None, *, silent: bool = False) -> None:
        if err or not r:
            if not silent:
                self.on_toast(err or "Could not import keys from Mudos Desktop")
            return
        meta = r.get("metadata") or {}
        romm = r.get("romm") or {}
        ra = r.get("retroachievements") or {}
        hs = r.get("homesaves") or {}
        defs = r.get("defaults") or {}
        self.e_igdb_id.set_text(str(meta.get("igdbClientId") or ""))
        self.e_igdb_secret.set_text(str(meta.get("igdbClientSecret") or ""))
        self.e_sgdb.set_text(str(meta.get("sgdbKey") or ""))
        self.e_romm_url.set_text(str(romm.get("url") or ""))
        self.e_romm_token.set_text(str(romm.get("token") or ""))
        self.e_ra_user.set_text(str(ra.get("username") or ""))
        self.e_ra_key.set_text(str(ra.get("apiKey") or ""))
        self._ra_token = str(ra.get("token") or "")
        self.e_hs_host.set_text(str(hs.get("host") or ""))
        self._hs_port = int(hs.get("port") or 22)
        self.e_hs_user.set_text(str(hs.get("user") or ""))
        self.e_hs_path.set_text(str(hs.get("path") or hs.get("folder") or ""))
        self.c_perf.set_selected(max(0, min(4, int(defs.get("perfOverlayLevel") or 0))))
        self._auto_imported = True
        if not silent:
            self.on_toast("Imported portable keys & defaults from Mudos Desktop")

    def build_seed(self) -> dict[str, Any]:
        fn = _seed_builder()
        theme_id = THEMES[self.c_theme.get_selected()][1]
        return fn(
            build=self.selected_build,
            igdb_client_id=self.e_igdb_id.get_text(),
            igdb_client_secret=self.e_igdb_secret.get_text(),
            sgdb_key=self.e_sgdb.get_text(),
            romm_url=self.e_romm_url.get_text(),
            romm_token=self.e_romm_token.get_text(),
            ra_username=self.e_ra_user.get_text(),
            ra_api_key=self.e_ra_key.get_text(),
            ra_token=self._ra_token,
            homesaves_host=self.e_hs_host.get_text(),
            homesaves_port=self._hs_port,
            homesaves_user=self.e_hs_user.get_text(),
            homesaves_path=self.e_hs_path.get_text(),
            wifi_ssid=self.e_wifi_ssid.get_text(),
            wifi_psk=self.e_wifi_psk.get_text(),
            theme=theme_id,
            perf_overlay_level=self.c_perf.get_selected(),
        )

    def _console_key(self, host: str) -> dict | None:
        """A Home Saves key for the console being seeded (B12), made and put on
        the server by this machine's own Home Saves; None when that is not set
        up or the server can't be reached (the console then asks once). Called
        off the main loop: it waits for the answer. host: the seed's Home
        Saves server, read on the main loop (GTK is not for threads: P2-36)."""
        if not self.daemon or not (host or "").strip():
            return None
        got: dict[str, Any] = {}
        done = threading.Event()

        def answer(r, err) -> bool:
            got.update(result=r, error=err)
            done.set()
            return False

        self.daemon.call("saves.homeConsoleKey", {}, answer)
        if not done.wait(60) or got.get("error") or not isinstance(got.get("result"), dict):
            return None
        return got["result"]

    def _save_seed_only(self) -> None:
        if not self.e_wifi_psk.get_text():
            self._choose_seed_file(False)
            return
        dlg = Adw.AlertDialog(
            heading="Include the Wi-Fi password?",
            body="Anyone who opens the file can read it. Without it, you choose your Wi-Fi during setup.")
        dlg.add_response("cancel", "Cancel")
        dlg.add_response("include", "Include Password")
        dlg.add_response("without", "Leave It Out")
        dlg.set_default_response("without")
        dlg.set_close_response("cancel")
        dlg.connect("response", lambda _d, resp: resp in ("include", "without")
                    and self._choose_seed_file(resp == "include"))
        dlg.present(self.parent_win)

    def _choose_seed_file(self, wifi_password: bool) -> None:
        dlg = Gtk.FileDialog(title="Save mudos-seed.json", initial_name="mudos-seed.json")

        def done(d, res) -> None:
            try:
                gf = d.save_finish(res)
            except Exception:  # noqa: BLE001
                return
            if not gf or not gf.get_path():
                return
            dst = Path(gf.get_path())
            try:
                seed, cleaned = plain_export(self.build_seed(), wifi_password=wifi_password)
                write_private(dst, json.dumps(seed, indent=2))
            except Exception as err:  # noqa: BLE001 - told, not lost
                self.on_toast(f"Could not save {dst.name}: {err}")
            else:
                self.on_toast(f"Saved {dst.name}. " + ADDRESS_CLEANED if cleaned
                              else f"Saved {dst.name} without keys, tokens or sign-ins")

        dlg.save(self.parent_win, None, done)

    def _confirm_flash(self) -> None:
        if self._flashing or not self.drives:
            return
        drive = self._chosen_drive()
        if drive is None:
            self.on_toast("Choose a USB drive first.")
            return
        spec = next(b for b in BUILDS if b.id == self.selected_build)
        body = (f"ALL DATA on {drive.label} will be permanently erased and replaced with a bootable "
                f"Mudos ({spec.name}) installer + your MUDOS-SEED configuration.")
        if drive.mounted:
            # What is on it, by name (P1-17): a backup disk shows its volumes.
            shown = ", ".join(drive.mounted[:4]) + ("…" if len(drive.mounted) > 4 else "")
            body += f"\n\nIn use on this PC now: {shown}. These will be erased too."
        dlg = Adw.AlertDialog(heading=f"Erase {drive.path} and flash {spec.name}?", body=body)
        dlg.add_response("cancel", "Cancel")
        dlg.add_response("flash", "Erase & Flash USB")
        dlg.set_response_appearance("flash", Adw.ResponseAppearance.DESTRUCTIVE)
        dlg.set_default_response("cancel")

        def chosen(_d, resp: str) -> None:
            if resp != "flash":
                return
            if drive.large:
                self._confirm_large(drive)
            else:
                self._start_flash(drive)
        dlg.connect("response", chosen)
        dlg.present(self.parent_win)

    def _confirm_large(self, drive: UsbDrive) -> None:
        """A second question for a drive over 128 GB (P1-17): installer
        sticks are small, and a big USB disk is usually someone's backups."""
        dlg = Adw.AlertDialog(
            heading=f"{drive.size_gb} is large for a USB stick",
            body=f"{drive.label} is bigger than 128 GB. Drives this size are usually backup or external "
                 "disks, not installer sticks. Erase it anyway?",
        )
        dlg.add_response("cancel", "Cancel")
        dlg.add_response("flash", "Erase This Drive")
        dlg.set_response_appearance("flash", Adw.ResponseAppearance.DESTRUCTIVE)
        dlg.set_default_response("cancel")
        dlg.connect("response", lambda _d, resp: self._start_flash(drive) if resp == "flash" else None)
        dlg.present(self.parent_win)

    def _set_progress(self, frac: float, title: str, subtitle: str = "") -> None:
        def apply() -> bool:
            if self._flash_cancel is not None and self._flash_cancel.event.is_set():
                return False
            self.progress_bar.set_visible(True)
            if frac < 0:
                self.progress_bar.set_text("")
                self.progress_bar.pulse()
            else:
                self.progress_bar.set_fraction(max(0.0, min(1.0, frac)))
                self.progress_bar.set_text(f"{int(frac * 100)}%")
            self.progress_row.set_title(GLib.markup_escape_text(title))
            if subtitle:
                self.progress_row.set_subtitle(GLib.markup_escape_text(subtitle))
            return False
        GLib.idle_add(apply)

    def _cancel_flash(self) -> None:
        if self._flash_cancel is not None:
            self._flash_cancel.cancel()
            self.cancel_btn.set_sensitive(False)
            self.progress_row.set_title("Cancelling USB creation…")
            self.progress_row.set_subtitle("Waiting for the current operation to stop.")

    def _close_during_flash(self, _window: Gtk.Window) -> bool:
        if self._pin_dialog is not None and self._flash_cancel is None:
            ask = Adw.AlertDialog(
                heading="Close Before the Console Has the PIN?",
                body="The PIN is not shown again. Without it, the console cannot unlock the sign-ins "
                     "on the stick.")
            ask.add_response("back", "Keep Showing the PIN")
            ask.add_response("close", "Close Anyway")
            ask.set_response_appearance("close", Adw.ResponseAppearance.DESTRUCTIVE)
            ask.set_default_response("back")
            ask.set_close_response("back")

            def answered(_d, response: str) -> None:
                if response == "close" and self._pin_dialog is not None:
                    self._pin_dialog.force_close()
                    self._pin_dialog = None
                    self.parent_win.close()
            ask.connect("response", answered)
            ask.present(self.parent_win)
            return True
        if self._flash_cancel is None:
            return False
        if self._flash_cancel.event.is_set():
            self._close_after_flash = True      # already stopping: close once it has
            return True
        if self._stop_dialog is not None:
            return True
        # Closing used to stop the write without a word, leaving a stick that
        # looks finished and does not start.
        ask = Adw.AlertDialog(
            heading="Stop Creating the USB Stick?",
            body="The stick is not finished. If you stop now, create it again before using it.")
        ask.add_response("back", "Keep Going")
        ask.add_response("stop", "Stop and Close")
        ask.set_response_appearance("stop", Adw.ResponseAppearance.DESTRUCTIVE)
        ask.set_default_response("back")
        ask.set_close_response("back")

        def stop_answered(_d, response: str) -> None:
            self._stop_dialog = None
            if response != "stop":
                return
            if self._flash_cancel is None:      # it finished meanwhile: its result stays on screen
                return
            self._close_after_flash = True
            self._cancel_flash()
        ask.connect("response", stop_answered)
        self._stop_dialog = ask
        ask.present(self.parent_win)
        return True

    def _finish_flash(self, ok: bool, message: str, *, cancelled: bool = False,
                      accounts_missed: bool = False) -> None:
        def apply() -> bool:
            self._flashing = False
            self._flash_cancel = None
            if self._stop_dialog is not None:
                self._stop_dialog.force_close()
                self._stop_dialog = None
            self.cancel_btn.set_visible(False)
            self.flash_btn.set_sensitive(bool(self.drives))
            # Sign-ins not taken by the stick: the staging daemon comes back.
            self.accounts.resume()
            title = ("USB Stick Ready, Without Your Sign-ins" if ok and accounts_missed
                     else "USB Stick Ready" if ok else "USB Creation Cancelled" if cancelled
                     else "USB Creation Failed")
            self.progress_row.set_title(title)
            self.progress_row.set_subtitle(GLib.markup_escape_text(message))
            if ok:
                self.progress_bar.set_fraction(1.0)
                self.progress_bar.set_text("100%")
                self.refresh_drives()
            else:
                self.progress_bar.set_visible(False)
            if self._close_after_flash:
                self._close_after_flash = False
                self.parent_win.close()
                return False
            if ok and accounts_missed:
                dlg = Adw.AlertDialog(
                    heading="Your Sign-ins Are Not on This Stick",
                    body="The stick installs Mudos, but your sign-ins could not be added to it, so the "
                         "console will not ask for a PIN. They are still signed in here: create the "
                         "stick again to add them, or sign in on the console after installing.")
                dlg.add_response("ok", "OK")
                dlg.set_default_response("ok")
                dlg.present(self.parent_win)
            elif not (ok or cancelled):
                dlg = Adw.AlertDialog(heading="USB Creation Failed", body=message)
                dlg.add_response("ok", "OK")
                dlg.set_default_response("ok")
                dlg.present(self.parent_win)
            self.on_toast(message)
            return False
        GLib.idle_add(apply)

    def _show_pin(self, pin: str, left_off: str = "") -> bool:
        """The PIN stays on screen until the console has taken it (P12): the
        PC keeps no copy of the sign-ins, so a PIN closed by mistake means
        signing in again on the console. Escape and clicks outside do nothing;
        only the buttons close it, and closing the app asks first.
        ``left_off``: a sign-in made here that the stick does not carry."""
        dlg = Adw.Dialog(title="Console PIN", can_close=False, content_width=520)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18,
                      margin_top=30, margin_bottom=24, margin_start=30, margin_end=30)
        heading = Gtk.Label(label="Enter this PIN on the console", wrap=True, justify=Gtk.Justification.CENTER)
        heading.add_css_class("title-2")
        code = Gtk.Label(selectable=True)
        code.set_markup(f"<span size='400%' weight='bold' font_features='tnum'>{GLib.markup_escape_text(pin[:3])}"
                        f" {GLib.markup_escape_text(pin[3:])}</span>")
        body = Gtk.Label(
            label="On its first start the console asks for this PIN once, then signs in to the accounts "
                  "you chose. The installer copies them, so the stick can be removed once Mudos is "
                  "installed. This PC keeps no copy of them: keep this open until the console has "
                  "accepted the PIN.",
            wrap=True, justify=Gtk.Justification.CENTER, max_width_chars=48)
        body.add_css_class("dim-label")
        done = Gtk.Button(label="The Console Accepted the PIN")
        done.add_css_class("suggested-action")
        done.add_css_class("pill")
        skip = Gtk.Button(label="I'll Sign In on the Console Instead")
        skip.add_css_class("flat")
        for w in (heading, code, body):
            box.append(w)
        if left_off:
            box.append(Gtk.Label(label=f"{left_off}.", wrap=True, justify=Gtk.Justification.CENTER,
                                 max_width_chars=48, css_classes=["warning"]))
        box.append(done)
        box.append(skip)
        dlg.set_child(box)

        def close(*_a) -> None:
            self._pin_dialog = None
            dlg.force_close()

        def confirm_skip(*_a) -> None:
            ask = Adw.AlertDialog(
                heading="Close Without the PIN?",
                body="The PIN is not shown again. Without it, the console cannot unlock the sign-ins "
                     "on the stick, and you sign in to each store on the console instead.")
            ask.add_response("back", "Keep Showing the PIN")
            ask.add_response("close", "Close")
            ask.set_response_appearance("close", Adw.ResponseAppearance.DESTRUCTIVE)
            ask.set_default_response("back")
            ask.set_close_response("back")
            ask.connect("response", lambda _d, r: close() if r == "close" else None)
            ask.present(self.parent_win)

        done.connect("clicked", close)
        skip.connect("clicked", confirm_skip)
        self._pin_dialog = dlg
        dlg.present(self.parent_win)
        done.grab_focus()
        return False

    def _start_flash(self, drive: UsbDrive) -> None:
        if self._flashing:
            return
        writer = _find_usb_writer()
        if not writer:
            self.on_toast("mudos-usb-writer helper not found.")
            return
        seed_payload = self.build_seed()
        # Accounts: the choices are read here, on the main loop.
        accounts_on = self.accounts.active
        accounts_pin = self.accounts.pin
        accounts_one_time = self.accounts.one_time.get_active()
        accounts_runtimes = self.accounts.runtimes.get_active()
        build_id = self.selected_build
        channel = self.selected_channel
        local_iso = self.local_iso
        cancel = FlashCancellation()
        self._flashing = True
        self._flash_cancel = cancel
        self.flash_btn.set_sensitive(False)
        self.cancel_btn.set_sensitive(True)
        self.cancel_btn.set_visible(True)

        def worker() -> None:
            seed_file = None
            accounts_file = None
            seed_out = seed_payload
            success = stopped = accounts_missed = False
            iso_sha = ""
            message = "USB creation failed."
            try:
                cancel.check()
                # Step 1: Locate or download ISO
                if local_iso is not None:
                    iso_path = local_iso
                    self._set_progress(0.05, "Preparing local ISO…", str(iso_path))
                else:
                    chan_label = next((lbl for lbl, cid in CHANNELS if cid == channel), channel)
                    self._set_progress(-1.0, "Checking GitHub Releases…", f"Looking up latest {build_id} ISO ({chan_label})")
                    asset = fetch_latest_iso_asset(build_id, channel=channel)
                    cancel.check()
                    if not asset:
                        raise RuntimeError(
                            f"No published '{build_id}' ISO release found on GitHub ({chan_label}) yet. "
                            "Switch Release Channel, select a local .iso, or build one locally."
                        )
                    iso_path = download_iso(
                        asset,
                        lambda f, msg: self._set_progress(f * 0.45, "Downloading Mudos OS ISO…", msg),
                        cancel.event,
                    )
                    iso_sha = asset["sha256"]

                cancel.check()
                # Step 2: Write temporary restricted seed file, with a Home
                # Saves key made for this console (B12) when Home Saves is on here.
                # Only with an accounts PIN: the key then travels encrypted.
                # A plain stick would carry an SSH key already trusted by the
                # server (v1 review P1-2), so none is made for it.
                if accounts_on and seed_payload.get("homesaves", {}).get("host"):
                    self._set_progress(0.46, "Adding the console to Home Saves…", "")
                    if key := self._console_key(seed_payload["homesaves"]["host"]):
                        seed_payload["homesaves"]["consoleKey"] = key
                cancel.check()
                if accounts_on:
                    # Sign-ins and secret keys: encrypted with the PIN. The plain
                    # seed keeps what the installer and first boot need unattended.
                    self._set_progress(0.47, "Encrypting your accounts…", "")
                    from mudosd.seed import split_seed
                    plain, secret = split_seed(seed_payload)
                    bundle = self.accounts.build_bundle(secret, pin=accounts_pin, runtimes=accounts_runtimes)
                    if bundle and len(bundle) > MAX_ACCOUNTS_BYTES:
                        raise RuntimeError("Your sign-ins are too big for a Mudos stick. The drive was not touched. "
                                           "Sign out of one account here and try again.")
                    if bundle:
                        seed_out = {**plain, "accountsOneTime": accounts_one_time}
                        fd, tmp_name = tempfile.mkstemp(prefix="mudos-accounts-", suffix=".enc")
                        accounts_file = Path(tmp_name)
                        os.fchmod(fd, 0o600)
                        with os.fdopen(fd, "wb") as fh:
                            fh.write(bundle)
                cancel.check()
                if accounts_file is None:
                    # Nothing encrypted: keys, tokens, passwords and SSH keys
                    # stay on this PC; the console asks for them (P1-2).
                    from mudosd.seed import strip_secrets
                    seed_out, cleaned = without_address_sign_ins(strip_secrets(seed_payload))
                    if cleaned:
                        GLib.idle_add(lambda: self.on_toast(ADDRESS_CLEANED) and False)
                fd, tmp_name = tempfile.mkstemp(prefix="mudos-seed-", suffix=".json")
                seed_file = Path(tmp_name)
                os.fchmod(fd, 0o600)
                with os.fdopen(fd, "w", encoding="utf-8") as fh:
                    json.dump(seed_out, fh, indent=2)

                # Step 3: Invoke privileged polkit writer, for the drive that
                # was confirmed: minutes of download can pass, and another
                # disk can take its /dev name (P1-17). The writer checks again.
                if same_drive(drive) is None:
                    raise RuntimeError(f"{drive.label} is no longer connected, or {drive.path} is now a "
                                       "different drive. Nothing was written: choose the drive again.")
                self._set_progress(0.48, "Waiting for administrator authorization…", f"Target: {drive.path}")
                pkexec = shutil.which("pkexec")
                cmd = ([pkexec] if pkexec and os.geteuid() != 0 else []) + [
                    str(writer), "--iso", str(iso_path), "--device", drive.path, "--seed", str(seed_file),
                    "--cancel-on-stdin", "--expect-size", str(drive.size_bytes), "--expect-serial=" + drive.serial,
                    "--expect-diskseq", drive.diskseq,
                ] + (["--expect-sha256", iso_sha] if iso_sha else []) + (["--accounts", str(accounts_file)] if accounts_file else [])
                cancel.check()
                last_err = ""
                done_detail = ""
                cancelled_detail = ""
                with subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                      stderr=subprocess.STDOUT, text=True, errors="replace") as proc:
                    assert proc.stdout is not None
                    cancel.watch_writer(proc)
                    try:
                        for line in proc.stdout:
                            line = line.strip()
                            if not line:
                                continue
                            try:
                                ev = json.loads(line)
                                if not isinstance(ev, dict):
                                    last_err = line
                                    continue
                                stage = str(ev.get("stage") or "Writing USB…")
                                detail = str(ev.get("detail") or "")
                                frac = 0.50 + 0.50 * float(ev.get("progress", 0.0))
                                if stage == "Done":
                                    done_detail = detail
                                elif stage == "Cancelled":
                                    cancelled_detail = detail
                                self._set_progress(frac, stage, detail)
                            except (TypeError, ValueError):
                                last_err = line
                        rc = proc.wait()
                    finally:
                        cancel.close()
                if rc == WRITER_CANCELLED or (rc == 126 and cancel.event.is_set()):
                    raise Cancelled(cancelled_detail)
                if rc == 126 and pkexec and os.geteuid() != 0:
                    # pkexec 126: the password prompt was dismissed. Not a lockout (P2-39).
                    raise Cancelled("Cancelled at the password prompt. The USB stick was not touched.")
                if rc == 127 and pkexec and os.geteuid() != 0:
                    # pkexec 127: the password refused. Three wrong passwords lock
                    # the account for a while (pam_faillock), and the prompt then
                    # rejects even the right one (UAT DSK-20).
                    raise RuntimeError(
                        "Administrator authorization failed, so the USB stick was not touched. "
                        "After several wrong passwords your account is locked for about "
                        "10 minutes; wait, then try again.")
                if rc:
                    raise RuntimeError(last_err or f"USB writer exited with status {rc}")
                success = True
                message = done_detail or f"Bootable Mudos ({build_id}) USB stick created."
                if accounts_file and "could not be added" not in message:
                    # The stick holds the sign-ins now: this PC keeps none.
                    self.accounts.written()
                    left_off = self.accounts.connect_left_off
                    if left_off:
                        message = f"{message} {left_off}."
                    GLib.idle_add(self._show_pin, accounts_pin, left_off)
                elif accounts_file:
                    # B27: easy to miss at the end of a "ready" message, so
                    # the console was installed expecting a PIN it never asked.
                    accounts_missed = True
            except Cancelled as err:
                stopped = True
                message = str(err) or "Cancelled before writing to the USB."
            except Exception as err:  # noqa: BLE001
                message = str(err)
            finally:
                for tmp in (seed_file, accounts_file):
                    if tmp:
                        try:
                            tmp.unlink(missing_ok=True)
                        except OSError:
                            pass
                self._finish_flash(success, message, cancelled=stopped, accounts_missed=accounts_missed)

        threading.Thread(target=worker, name="mudos-usb-flash", daemon=True).start()
