"""Dedicated multi-step first-run onboarding wizard for Mudos Desktop.

Flow:
  1. Choose Stores & Services (Steam, Epic, GOG, Emulation/RomM, LSFG-VK, MangoHud, Home Saves)
  2. Install Required Services & Packages (one-click bundled tool downloader + package-manager installer;
     gates Next until selected services are installed, or user explicitly clicks "Set Up Later")
  3. PC Game Stores (only shows selected stores; auto-detects Steam + direct API key links)
  4. Artwork & Game Info (SteamGridDB & IGDB keys with direct browser links & live verification)
  5. Emulation & Achievements (RomM + RetroAchievements, shown if selected)
  6. Enhancements & Saves (LSFG-VK, MangoHud, Home Save Backups, shown if selected)
  7. Ready to Play (live configuration summary)
"""

from __future__ import annotations

import subprocess
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

from gi.repository import Adw, Gdk, GLib, Gtk

from .config import load_prefs, save_prefs
from .daemon import DaemonClient
from .deps import (
    BUNDLED_TOOLS,
    FEATURES,
    SYSTEM_PACKAGES,
    detect_package_manager,
    feature_missing_names,
    forget_installed,
    install_bundled_tool,
    is_bundled_installed,
    is_package_installed,
    missing_for_features,
    package_install_command,
    requirements_for_features,
)
from .dialogs import (
    open_homesaves_dialog,
    open_provider_signin_dialog,
    open_social_signin_dialog,
)
from .guides import KEY_GUIDES, make_link_button, open_url
from .signin_logic import (
    DESKTOP_STORES,
    RUNTIME_STORES,
    SOCIAL_NETWORKS,
    runtime_row_state,
    social_row_state,
    store_row_state,
)

# Stores with a feature switch on step 1 (their rows follow it); Xbox's row is always shown.
STORE_FEATURES = ("epic", "gog", "ea", "ubisoft", "battlenet")

PERF_NAMES = ["Off", "FPS", "Compact", "Detailed", "Full"]
MASK_SENTINEL = "••••••••••••••••"


def _esc(text: str) -> str:
    return GLib.markup_escape_text(text)


class OnboardingWindow(Adw.ApplicationWindow):
    def __init__(
        self,
        app: Adw.Application,
        daemon: DaemonClient,
        on_finish: Callable[[], None],
    ) -> None:
        super().__init__(application=app, title="Set Up Mudos")
        self.set_default_size(860, 760)
        self.daemon = daemon
        self._on_finish = on_finish
        # Background sign-ins (Discord's device flow) finish in the daemon after
        # the browser step; follow them so the rows update (UAT DSK-03).
        self.daemon.on_notification(self._on_daemon_notification)
        self.connect("close-request", lambda *_: self.daemon.off_notification(self._on_daemon_notification) or False)
        self._step_idx = 0
        self._guard = False
        self._dirty_keys: set[str] = set()
        self._installing_bundled = False
        self._installing_pkgs = False

        # Initial feature selection (saved prefs or smart defaults)
        prefs = load_prefs()
        saved_feats = prefs.get("enabled_features")
        if isinstance(saved_feats, list):
            self._selected: set[str] = {str(x) for x in saved_feats}
        else:
            self._selected = {f.id for f in FEATURES if f.default_enabled or not feature_missing_names(f.id)}

        # Cached live status for the final summary screen
        self._steam_info: dict[str, Any] = {}
        self._providers: dict[str, dict[str, Any]] = {}
        self._meta_info: dict[str, Any] = {}
        self._ra_info: dict[str, Any] = {}
        self._fg_info: dict[str, Any] = {}
        self._po_info: dict[str, Any] = {}
        self._hs_info: dict[str, Any] = {}
        self._social: dict[str, Any] = {}

        self.toast_overlay = Adw.ToastOverlay()
        toolbar = Adw.ToolbarView()

        # ---- Header -------------------------------------------------------
        header = Adw.HeaderBar()
        self.win_title = Adw.WindowTitle(title="Set Up Mudos", subtitle="")
        header.set_title_widget(self.win_title)

        skip_all_btn = Gtk.Button(label="Skip Setup")
        skip_all_btn.add_css_class("flat")
        skip_all_btn.set_tooltip_text("Jump straight to Mudos Launcher (you can re-run setup from the menu anytime)")
        skip_all_btn.connect("clicked", lambda *_: self._complete())
        header.pack_end(skip_all_btn)
        toolbar.add_top_bar(header)

        # ---- Progress bar + Stack -----------------------------------------
        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self.progress = Gtk.ProgressBar(fraction=0.15)
        self.progress.add_css_class("osd")
        body.append(self.progress)

        self.stack = Gtk.Stack(
            transition_type=Gtk.StackTransitionType.SLIDE_LEFT_RIGHT,
            transition_duration=220,
            vexpand=True,
        )
        self.stack.add_named(self._build_select_step(), "select")
        self.stack.add_named(self._build_install_step(), "install")
        self.stack.add_named(self._build_stores_step(), "stores")
        self.stack.add_named(self._build_metadata_step(), "metadata")
        self.stack.add_named(self._build_retro_step(), "retro")
        self.stack.add_named(self._build_extras_step(), "extras")
        self.stack.add_named(self._build_finish_step(), "finish")
        body.append(self.stack)

        toolbar.set_content(body)

        # ---- Bottom Action Bar --------------------------------------------
        bottom = Gtk.ActionBar()
        self.back_btn = Gtk.Button(label="Back")
        self.back_btn.connect("clicked", lambda *_: self._go(self._step_idx - 1))
        bottom.pack_start(self.back_btn)

        self.step_label = Gtk.Label(label="")
        self.step_label.add_css_class("dim-label")
        self.step_label.add_css_class("caption")
        bottom.set_center_widget(self.step_label)

        right_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.skip_step_btn = Gtk.Button(label="Skip for Now")
        self.skip_step_btn.add_css_class("flat")
        self.skip_step_btn.connect("clicked", lambda *_: self._go(self._step_idx + 1))
        right_box.append(self.skip_step_btn)

        self.next_btn = Gtk.Button(label="Next")
        self.next_btn.add_css_class("suggested-action")
        self.next_btn.add_css_class("pill")
        self.next_btn.connect("clicked", lambda *_: self._on_next())
        right_box.append(self.next_btn)
        bottom.pack_end(right_box)
        toolbar.add_bottom_bar(bottom)

        self.toast_overlay.set_child(toolbar)
        self.set_content(self.toast_overlay)

        self._refresh_select_badges()
        self._apply_feature_visibility()
        self._update_nav_chrome()

        self.daemon.on_connected(self._on_connected)
        if self.daemon.connected:
            self.refresh_all()

    def toast(self, text: str) -> None:
        self.toast_overlay.add_toast(Adw.Toast(title=text, timeout=4))

    def _active_steps(self) -> list[tuple[str, str]]:
        steps: list[tuple[str, str]] = [("select", "Choose Stores & Services")]
        if self._selected:
            steps.append(("install", "Install Required Services"))
        if self._selected & {"steam", "xodus", *STORE_FEATURES}:
            steps.append(("stores", "PC Game Stores"))
        steps.append(("metadata", "Artwork & Game Info (optional)"))
        if "emulation" in self._selected:
            steps.append(("retro", "Emulation & Achievements"))
        if self._selected & {"lsfg", "mangohud", "homesaves"}:
            steps.append(("extras", "Enhancements & Saves"))
        steps.append(("finish", "Ready to Play"))
        return steps

    def _on_connected(self, connected: bool) -> None:
        if connected:
            self.refresh_all()

    def refresh_all(self) -> None:
        self.daemon.call("steamDesktop.status", {}, self._on_steam_status)
        self.daemon.call("library.providers", {}, self._on_providers)
        self.daemon.call("metadata.status", {}, self._on_meta_status)
        self.daemon.call("achievements.retroStatus", {}, self._on_ra_status)
        self.daemon.call("framegen.status", {}, self._on_fg_status)
        self.daemon.call("perfoverlay.status", {}, self._on_po_status)
        self.daemon.call("saves.homeStatus", {}, self._on_hs_status)
        self.daemon.call("social.overview", {}, self._on_social_status)

    def _wrap_page(self, page: Adw.PreferencesPage) -> Gtk.ScrolledWindow:
        return Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True, child=page)

    # ======================================================================
    # Step 1: Choose Stores, Runners & Optional Services
    # ======================================================================
    def _build_select_step(self) -> Gtk.Widget:
        page = Adw.PreferencesPage()

        stores_grp = Adw.PreferencesGroup(
            title="Choose Your Game Stores &amp; Runners",
            description="Select the stores and features you want to use in Mudos Desktop. "
                        "On the next screen we'll check and help install any required tools or packages.",
        )
        extras_grp = Adw.PreferencesGroup(
            title="Optional Enhancements &amp; Save Backups",
            description="Toggle frame generation, performance overlay, and SFTP home save backups.",
        )

        self._feat_switches: dict[str, Adw.SwitchRow] = {}
        self._feat_base_sub: dict[str, str] = {}
        for feat in FEATURES:
            row = Adw.SwitchRow(title=feat.title, subtitle=feat.subtitle)
            row.set_active(feat.id in self._selected)
            row.connect("notify::active", self._on_feature_toggled, feat.id)
            self._feat_switches[feat.id] = row
            self._feat_base_sub[feat.id] = feat.subtitle
            if feat.id in ("steam", *STORE_FEATURES, "emulation"):
                stores_grp.add(row)
            else:
                extras_grp.add(row)

        page.add(stores_grp)
        page.add(extras_grp)
        return self._wrap_page(page)

    def _on_feature_toggled(self, row: Adw.SwitchRow, _pspec, feat_id: str) -> None:
        if row.get_active():
            self._selected.add(feat_id)
        else:
            self._selected.discard(feat_id)
        prefs = load_prefs()
        prefs["enabled_features"] = sorted(self._selected)
        save_prefs(prefs)
        self._apply_feature_visibility()
        self._update_nav_chrome()

    def _refresh_select_badges(self) -> None:
        for feat in FEATURES:
            row = self._feat_switches[feat.id]
            missing = feature_missing_names(feat.id)
            base = self._feat_base_sub[feat.id]
            if missing:
                tag = "Needs install: " + ", ".join(missing)
            else:
                tag = "Installed and ready"
            row.set_subtitle(f"{base}\n{_esc(tag)}")

    def _apply_feature_visibility(self) -> None:
        if hasattr(self, "steam_grp"):
            self.steam_grp.set_visible("steam" in self._selected)
        if hasattr(self, "other_stores_grp"):
            on = {pid for pid in STORE_FEATURES if pid in self._selected}
            self.other_stores_grp.set_visible(bool(on) or "xodus" in self._selected)
            for pid in STORE_FEATURES:
                self._prov_rows[pid].set_visible(pid in on)
            for pid, _name in RUNTIME_STORES:
                self._runtime_rows[pid].set_visible(pid in on)
        if hasattr(self, "fg_grp"):
            self.fg_grp.set_visible("lsfg" in self._selected)
        if hasattr(self, "po_grp"):
            self.po_grp.set_visible("mangohud" in self._selected)
        if hasattr(self, "hs_grp"):
            self.hs_grp.set_visible("homesaves" in self._selected)

    # ======================================================================
    # Step 2: Install Required Services & Packages
    # ======================================================================
    def _build_install_step(self) -> Gtk.Widget:
        self.install_page = Adw.PreferencesPage()

        # Summary banner group
        self.install_banner_grp = Adw.PreferencesGroup()
        self.install_banner_row = Adw.ActionRow(title="Checking selected services…", subtitle="")
        self.install_banner_icon = Gtk.Image.new_from_icon_name("content-loading-symbolic")
        self.install_banner_row.add_prefix(self.install_banner_icon)
        recheck_btn = Gtk.Button(label="Re-check", valign=Gtk.Align.CENTER)
        recheck_btn.connect("clicked", lambda *_: self._refresh_install_step())
        self.install_banner_row.add_suffix(recheck_btn)
        self.install_banner_grp.add(self.install_banner_row)
        self.install_page.add(self.install_banner_grp)

        # Progress bar shared for bundled / package installs
        self.install_prog_grp = Adw.PreferencesGroup(visible=False)
        self.install_prog_row = Adw.ActionRow(title="Installing…", subtitle="")
        self.install_prog_bar = Gtk.ProgressBar(show_text=True, margin_top=6, margin_bottom=6)
        self.install_prog_grp.add(self.install_prog_row)
        self.install_prog_grp.add(self.install_prog_bar)
        self.install_page.add(self.install_prog_grp)

        # Dynamic groups recreated on refresh
        self._bundled_grp: Adw.PreferencesGroup | None = None
        self._pkgs_grp: Adw.PreferencesGroup | None = None
        return self._wrap_page(self.install_page)

    def _refresh_install_step(self) -> None:
        # Remove old dynamic groups
        if self._bundled_grp is not None:
            self.install_page.remove(self._bundled_grp)
            self._bundled_grp = None
        if self._pkgs_grp is not None:
            self.install_page.remove(self._pkgs_grp)
            self._pkgs_grp = None

        bundled_ids, pkg_ids = requirements_for_features(self._selected)
        miss_b, miss_p = missing_for_features(self._selected)
        total_missing = len([b for b in miss_b if b != "comet_galaxy"]) + len(miss_p)

        self.install_banner_icon.remove_css_class("success")
        self.install_banner_icon.remove_css_class("warning")
        if total_missing == 0:
            self.install_banner_icon.set_from_icon_name("emblem-ok-symbolic")
            self.install_banner_icon.add_css_class("success")
            self.install_banner_row.set_title("All Selected Services Are Installed")
            self.install_banner_row.set_subtitle("Everything needed for your selected stores and features is ready. Click Next to continue.")
        else:
            self.install_banner_icon.set_from_icon_name("dialog-warning-symbolic")
            self.install_banner_icon.add_css_class("warning")
            self.install_banner_row.set_title(f"{total_missing} Required Service(s) Missing")
            self.install_banner_row.set_subtitle(
                "Install the missing tools and packages below before continuing, or click 'Set Up Later' to skip for now."
            )

        # ---- Bundled Mudos tools group ------------------------------------
        visible_bundled = [b for b in bundled_ids if b != "comet_galaxy"]
        if visible_bundled:
            grp = Adw.PreferencesGroup(
                title="Mudos Store &amp; Save Tools (Automatic Install)",
                description="Downloaded directly with SHA-256 verification into ~/.local/lib/mudos/bin — no administrator password required.",
            )
            for bid in visible_bundled:
                spec = BUNDLED_TOOLS[bid]
                ok = is_bundled_installed(bid)
                if bid == "comet":
                    ok = ok and is_bundled_installed("comet_galaxy")
                row = Adw.ActionRow(
                    title=_esc(spec.name),
                    subtitle=_esc(f"{spec.description} · {'Installed' if ok else 'Not installed'}"),
                )
                ic = Gtk.Image.new_from_icon_name("emblem-ok-symbolic" if ok else "folder-download-symbolic")
                ic.add_css_class("success" if ok else "warning")
                row.add_prefix(ic)
                grp.add(row)

            if miss_b:
                act_row = Adw.ActionRow(
                    title="Install Missing Store Tools",
                    subtitle=_esc("Will install: " + ", ".join(BUNDLED_TOOLS[b].name for b in miss_b if b != "comet_galaxy")),
                )
                btn = Gtk.Button(label="Install Bundled Tools", valign=Gtk.Align.CENTER)
                btn.add_css_class("suggested-action")
                btn.set_sensitive(not self._installing_bundled)
                btn.connect("clicked", lambda *_, ids=list(miss_b): self._run_bundled_install(ids))
                act_row.add_suffix(btn)
                grp.add(act_row)

            self._bundled_grp = grp
            self.install_page.add(grp)

        # ---- System packages group ----------------------------------------
        if pkg_ids:
            pm = detect_package_manager()
            grp = Adw.PreferencesGroup(
                title="System Packages",
                description="Installed via your Linux distribution's package manager.",
            )
            for pid in pkg_ids:
                spec = SYSTEM_PACKAGES[pid]
                ok = is_package_installed(pid)
                row = Adw.ActionRow(
                    title=_esc(spec.name),
                    subtitle=_esc(f"{spec.description} · {'Installed' if ok else 'Not installed'}"),
                )
                ic = Gtk.Image.new_from_icon_name("emblem-ok-symbolic" if ok else "package-x-generic-symbolic")
                ic.add_css_class("success" if ok else "warning")
                row.add_prefix(ic)
                grp.add(row)

            if miss_p:
                argv, pretty = package_install_command(miss_p, for_pkexec=True)
                cmd_row = Adw.ActionRow(
                    title="Install Missing System Packages",
                    subtitle=_esc(pretty),
                )
                btns = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6, valign=Gtk.Align.CENTER)
                copy_btn = Gtk.Button(label="Copy Command")
                copy_btn.connect("clicked", lambda *_, c=pretty: self._copy_command(c))
                btns.append(copy_btn)
                if pm and argv:
                    inst_btn = Gtk.Button(label="Install Now")
                    inst_btn.add_css_class("suggested-action")
                    inst_btn.set_sensitive(not self._installing_pkgs)
                    inst_btn.connect("clicked", lambda *_, a=argv, p=pretty: self._run_package_install(a, p))
                    btns.append(inst_btn)
                cmd_row.add_suffix(btns)
                grp.add(cmd_row)

            self._pkgs_grp = grp
            self.install_page.add(grp)

        self._refresh_select_badges()
        self._update_nav_chrome()

    def _copy_command(self, cmd: str) -> None:
        display = Gdk.Display.get_default()
        if display:
            display.get_clipboard().set(cmd)
            self.toast("Copied install command to clipboard — click Re-check after running it")

    def _set_install_progress(self, visible: bool, frac: float = 0.0, title: str = "", subtitle: str = "") -> None:
        def apply() -> bool:
            self.install_prog_grp.set_visible(visible)
            if visible:
                if title:
                    self.install_prog_row.set_title(_esc(title))
                if subtitle:
                    self.install_prog_row.set_subtitle(_esc(subtitle))
                if frac < 0:
                    self.install_prog_bar.pulse()
                else:
                    self.install_prog_bar.set_fraction(max(0.0, min(1.0, frac)))
                    self.install_prog_bar.set_text(f"{int(frac * 100)}%")
            return False

        GLib.idle_add(apply)

    def _run_bundled_install(self, tool_ids: list[str]) -> None:
        if self._installing_bundled:
            return
        self._installing_bundled = True
        self._refresh_install_step()
        self._set_install_progress(True, 0.0, "Installing Mudos store tools…", "Preparing downloads")

        def worker() -> None:
            err_msg = ""
            total = max(1, len(tool_ids))
            try:
                for idx, tid in enumerate(tool_ids):
                    spec = BUNDLED_TOOLS[tid]
                    base = idx / total
                    span = 1.0 / total
                    install_bundled_tool(
                        tid,
                        on_progress=lambda f, msg, b=base, s=span, n=spec.name: self._set_install_progress(
                            True, b + f * s, f"Installing {n}…", msg
                        ),
                    )
            except Exception as err:  # noqa: BLE001
                err_msg = str(err)

            def done() -> bool:
                self._installing_bundled = False
                self._set_install_progress(False)
                if err_msg:
                    self.toast(f"Tool install failed: {err_msg}")
                else:
                    self.toast("Store tools installed and verified!")
                self._refresh_install_step()
                self.refresh_all()
                return False

            GLib.idle_add(done)

        threading.Thread(target=worker, name="mudos-install-bundled", daemon=True).start()

    def _run_package_install(self, argv: list[str], pretty: str) -> None:
        if self._installing_pkgs:
            return
        self._installing_pkgs = True
        self._refresh_install_step()
        self._set_install_progress(True, -1.0, "Waiting for administrator authorization…", pretty)

        def worker() -> None:
            err_msg = ""
            try:
                proc = subprocess.Popen(
                    argv,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                )
                assert proc.stdout is not None
                last_line = ""
                for line in proc.stdout:
                    s = line.strip()
                    if s:
                        last_line = s
                        self._set_install_progress(True, -1.0, "Installing system packages…", s[:120])
                rc = proc.wait()
                if rc == 126 and argv and Path(argv[0]).name == "pkexec":
                    # The password prompt was dismissed: nothing failed (P2-39).
                    err_msg = "cancelled"
                elif rc != 0:
                    err_msg = last_line or f"Package installer exited with status {rc}"
            except Exception as err:  # noqa: BLE001
                err_msg = str(err)

            def done() -> bool:
                self._installing_pkgs = False
                self._set_install_progress(False)
                forget_installed()
                if err_msg == "cancelled":
                    self.toast("Package install cancelled.")
                elif err_msg:
                    self.toast(f"Package install did not complete: {err_msg}")
                else:
                    self.toast("System packages installed!")
                self._refresh_install_step()
                self.refresh_all()
                return False

            GLib.idle_add(done)

        threading.Thread(target=worker, name="mudos-install-pkgs", daemon=True).start()

    # ======================================================================
    # Step 3: PC Game Stores (Steam, Epic, GOG)
    # ======================================================================
    def _build_stores_step(self) -> Gtk.Widget:
        page = Adw.PreferencesPage()

        # Desktop Steam
        self.steam_grp = Adw.PreferencesGroup(
            title="Desktop Steam",
            description="Your installed Steam games are discovered automatically from local Steam library folders. "
                        "Optionally add a free Steam Web API key to browse and install your uninstalled Steam backlog.",
        )
        self.steam_status_row = Adw.ActionRow(title="Steam Client", subtitle="Detecting local Steam installation…")
        self.steam_status_row.add_prefix(Gtk.Image.new_from_icon_name("applications-games-symbolic"))
        self.steam_grp.add(self.steam_status_row)

        steam_guide = KEY_GUIDES["steam_apikey"]
        key_help = Adw.ActionRow(
            title="How to get a free Steam Web API Key",
            subtitle=_esc(steam_guide.steps),
        )
        links = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6, valign=Gtk.Align.CENTER)
        links.append(make_link_button("steam_apikey", self, label="Get API Key"))
        links.append(make_link_button("steam_privacy", self, label="Privacy"))
        key_help.add_suffix(links)
        self.steam_grp.add(key_help)

        self.steam_id_row = Adw.EntryRow(title="SteamID64 (auto-detected)")
        self.steam_grp.add(self.steam_id_row)

        self.steam_key_row = Adw.PasswordEntryRow(title="Steam Web API Key (optional)")
        self.steam_key_row.connect("changed", lambda *_: self._mark_dirty("steam_key"))
        clear_steam_btn = Gtk.Button(icon_name="edit-clear-symbolic", valign=Gtk.Align.CENTER,
                                     tooltip_text="Clear saved Steam Web API key")
        clear_steam_btn.connect("clicked", lambda *_: self._clear_steam_key())
        save_steam_btn = Gtk.Button(label="Save", valign=Gtk.Align.CENTER)
        save_steam_btn.add_css_class("suggested-action")
        save_steam_btn.connect("clicked", lambda *_: self._save_steam())
        self.steam_key_row.add_suffix(clear_steam_btn)
        self.steam_key_row.add_suffix(save_steam_btn)
        self.steam_grp.add(self.steam_key_row)
        page.add(self.steam_grp)

        # Epic, GOG, Xbox, EA, Ubisoft & Battle.net
        self.other_stores_grp = Adw.PreferencesGroup(
            title="Other PC Game Stores (Optional)",
            description="Sign in once to browse, install, and launch your libraries from these stores.",
        )
        self._prov_rows: dict[str, Adw.ActionRow] = {}
        self._prov_btns: dict[str, Gtk.Button] = {}
        for pid, title, desc in DESKTOP_STORES:
            row = Adw.ActionRow(title=_esc(title), subtitle=_esc(desc))
            btn = Gtk.Button(label="Sign In", valign=Gtk.Align.CENTER)
            btn.connect(
                "clicked",
                lambda *_, p=pid: open_provider_signin_dialog(
                    self, self.daemon, p, self.toast, on_done=self.refresh_all
                ),
            )
            row.add_suffix(btn)
            self._prov_rows[pid] = row
            self._prov_btns[pid] = btn
            self.other_stores_grp.add(row)
        # Ubisoft Connect's and Battle.net's own Windows clients sign in once too.
        self._runtime_rows: dict[str, Adw.ActionRow] = {}
        self._runtime_btns: dict[str, Gtk.Button] = {}
        for pid, title in RUNTIME_STORES:
            row = Adw.ActionRow(title=_esc(title), subtitle="Sign in to the store first")
            btn = Gtk.Button(label="Sign In", valign=Gtk.Align.CENTER, sensitive=False)
            btn.connect("clicked", lambda *_, p=pid: self._client_sign_in(p))
            row.add_suffix(btn)
            self._runtime_rows[pid] = row
            self._runtime_btns[pid] = btn
            self.other_stores_grp.add(row)
        page.add(self.other_stores_grp)

        # Social: Discord & Fluxer (#33)
        self.social_grp = social_grp = Adw.PreferencesGroup(
            title="Friends &amp; Social (Optional)",
            description="Connect Discord or Fluxer to see friends online and show what you are playing.",
            visible=False,
        )
        self._social_rows: dict[str, Adw.ActionRow] = {}
        self._social_btns: dict[str, Gtk.Button] = {}
        for nid, title, desc in SOCIAL_NETWORKS:
            row = Adw.ActionRow(title=_esc(title), subtitle=_esc(desc), visible=False)
            btn = Gtk.Button(label="Sign In", valign=Gtk.Align.CENTER)
            btn.connect("clicked", lambda *_, n=nid: self._connect_social(n))
            row.add_suffix(btn)
            self._social_rows[nid] = row
            self._social_btns[nid] = btn
            social_grp.add(row)
        page.add(social_grp)

        return self._wrap_page(page)

    # ======================================================================
    # Step 4: Artwork & Game Info (SteamGridDB & IGDB)
    # ======================================================================
    def _build_metadata_step(self) -> Gtk.Widget:
        page = Adw.PreferencesPage()

        sgdb_guide = KEY_GUIDES["sgdb"]
        sgdb_grp = Adw.PreferencesGroup(
            title="SteamGridDB — Box Art, Heroes &amp; Logos (Optional)",
            description="Recommended for enhanced artwork &amp; richer descriptions, but not required — skip anytime. Games already get artwork from their stores without it. "
                        "A free key adds crisp 2:3 cover art across Steam, Epic, GOG, Ports and Emulators. "
                        "Keys entered here can also be exported onto a Mudos OS USB stick later.",
        )
        sgdb_help = Adw.ActionRow(title="1. Generate your free SteamGridDB key", subtitle=_esc(sgdb_guide.steps))
        sgdb_help.add_suffix(make_link_button("sgdb", self))
        sgdb_grp.add(sgdb_help)

        self.sgdb_key_row = Adw.PasswordEntryRow(title="SteamGridDB API Key")
        self.sgdb_key_row.connect("changed", lambda *_: self._mark_dirty("sgdb"))
        sgdb_grp.add(self.sgdb_key_row)
        page.add(sgdb_grp)

        igdb_guide = KEY_GUIDES["igdb"]
        igdb_grp = Adw.PreferencesGroup(
            title="IGDB (via Twitch) — Descriptions, Genres &amp; Metadata (Optional)",
            description="Free Twitch Developer app credentials used to fetch game synopses, release years, genres, and series.",
        )
        igdb_help = Adw.ActionRow(title="2. Register a free Twitch Developer app", subtitle=_esc(igdb_guide.steps))
        igdb_help.add_suffix(make_link_button("igdb", self))
        igdb_grp.add(igdb_help)

        self.igdb_id_row = Adw.EntryRow(title="IGDB Client ID")
        self.igdb_id_row.connect("changed", lambda *_: self._mark_dirty("igdb_id"))
        self.igdb_secret_row = Adw.PasswordEntryRow(title="IGDB Client Secret")
        self.igdb_secret_row.connect("changed", lambda *_: self._mark_dirty("igdb_secret"))
        igdb_grp.add(self.igdb_id_row)
        igdb_grp.add(self.igdb_secret_row)

        self.meta_save_row = Adw.ActionRow(title="Metadata Keys Status", subtitle="Checking…")
        self.meta_save_btn = Gtk.Button(label="Verify & Save Keys", valign=Gtk.Align.CENTER)
        self.meta_save_btn.add_css_class("suggested-action")
        self.meta_save_btn.connect("clicked", lambda *_: self._save_metadata())
        self.meta_save_row.add_suffix(self.meta_save_btn)
        igdb_grp.add(self.meta_save_row)
        page.add(igdb_grp)

        return self._wrap_page(page)

    # ======================================================================
    # Step 5: Emulation, RomM & RetroAchievements
    # ======================================================================
    def _build_retro_step(self) -> Gtk.Widget:
        page = Adw.PreferencesPage()

        romm_guide = KEY_GUIDES["romm"]
        rom_grp = Adw.PreferencesGroup(
            title="ROM Library &amp; RomM Server (Optional)",
            description="Connect a self-hosted RomM server or drop ROMs &amp; BIOS files directly into your local Games folder.",
        )
        romm_row = Adw.ActionRow(title="RomM Server", subtitle=_esc(romm_guide.steps))
        romm_btns = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6, valign=Gtk.Align.CENTER)
        romm_btns.append(make_link_button("romm", self, label="Docs"))
        romm_connect = Gtk.Button(label="Connect", valign=Gtk.Align.CENTER)
        romm_connect.add_css_class("suggested-action")
        romm_connect.connect(
            "clicked",
            lambda *_: open_provider_signin_dialog(
                self, self.daemon, "romm", self.toast, on_done=self.refresh_all
            ),
        )
        romm_btns.append(romm_connect)
        romm_row.add_suffix(romm_btns)
        self._prov_rows["romm"] = romm_row
        self._prov_btns["romm"] = romm_connect
        rom_grp.add(romm_row)

        games_dir = Path.home() / "Games"
        local_row = Adw.ActionRow(
            title="Local ROMs &amp; BIOS Folder",
            subtitle=_esc(f"Drop ROMs or BIOS files into {games_dir / 'Inbox'} — Mudos sorts them automatically."),
        )
        open_dir_btn = Gtk.Button(label="Open Folder", valign=Gtk.Align.CENTER)
        open_dir_btn.connect("clicked", lambda *_: self._open_games_folder())
        local_row.add_suffix(open_dir_btn)
        rom_grp.add(local_row)
        page.add(rom_grp)

        ra_guide = KEY_GUIDES["retroachievements"]
        ra_grp = Adw.PreferencesGroup(
            title="RetroAchievements (Optional)",
            description="Track and unlock classic console achievements automatically across your emulators.",
        )
        ra_help = Adw.ActionRow(title="Get your RetroAchievements Web API Key", subtitle=_esc(ra_guide.steps))
        ra_help.add_suffix(make_link_button("retroachievements", self))
        ra_grp.add(ra_help)

        self.ra_user_row = Adw.EntryRow(title="RetroAchievements Username")
        self.ra_pass_row = Adw.PasswordEntryRow(title="Password (optional — signs emulators in once, not stored)")
        self.ra_key_row = Adw.PasswordEntryRow(title="Web API Key")
        self.ra_key_row.connect("changed", lambda *_: self._mark_dirty("ra_key"))
        ra_grp.add(self.ra_user_row)
        ra_grp.add(self.ra_pass_row)
        ra_grp.add(self.ra_key_row)

        self.ra_status_row = Adw.ActionRow(title="RetroAchievements Status", subtitle="Not configured")
        self.ra_save_btn = Gtk.Button(label="Sign In & Save", valign=Gtk.Align.CENTER)
        self.ra_save_btn.add_css_class("suggested-action")
        self.ra_save_btn.connect("clicked", lambda *_: self._save_ra())
        self.ra_status_row.add_suffix(self.ra_save_btn)
        ra_grp.add(self.ra_status_row)
        page.add(ra_grp)

        return self._wrap_page(page)

    # ======================================================================
    # Step 6: Frame Gen, Performance Overlay & Home Save Backups
    # ======================================================================
    def _build_extras_step(self) -> Gtk.Widget:
        page = Adw.PreferencesPage()

        lsfg_guide = KEY_GUIDES["lossless_scaling"]
        self.fg_grp = Adw.PreferencesGroup(
            title="Frame Generation (LSFG-VK)",
            description=_esc(lsfg_guide.steps),
        )
        self.fg_status_row = Adw.ActionRow(title="LSFG-VK Detection", subtitle="Checking…")
        self.fg_status_row.add_suffix(make_link_button("lossless_scaling", self, label="Steam Page"))
        self.fg_grp.add(self.fg_status_row)

        self.fg_switch = Adw.SwitchRow(title="Enable frame generation by default for all games")
        self.fg_switch.connect("notify::active", self._on_fg_change)
        self.fg_grp.add(self.fg_switch)

        self.fg_mult = Adw.ComboRow(title="Default multiplier", model=Gtk.StringList.new(["2×", "3×", "4×"]))
        self.fg_mult.connect("notify::selected", self._on_fg_change)
        self.fg_grp.add(self.fg_mult)

        self.fg_perf = Adw.SwitchRow(title="Performance mode", subtitle="Lower GPU overhead (recommended)")
        self.fg_perf.connect("notify::active", self._on_fg_change)
        self.fg_grp.add(self.fg_perf)
        page.add(self.fg_grp)

        self.po_grp = Adw.PreferencesGroup(
            title="Performance Overlay (MangoHud)",
            description="Choose the default FPS/telemetry HUD shown when launching games (always toggleable per game).",
        )
        self.po_combo = Adw.ComboRow(title="Default overlay detail", model=Gtk.StringList.new(PERF_NAMES))
        self.po_combo.connect("notify::selected", self._on_po_change)
        self.po_grp.add(self.po_combo)
        page.add(self.po_grp)

        self.hs_grp = Adw.PreferencesGroup(
            title="Home Server Save Backups (Optional)",
            description="Automatically back up PC and emulator saves to your NAS or Linux server over SFTP using Ludusavi.",
        )
        self.hs_status_row = Adw.ActionRow(title="Save Sync Server", subtitle="Not configured")
        hs_btn = Gtk.Button(label="Configure", valign=Gtk.Align.CENTER)
        hs_btn.connect(
            "clicked",
            lambda *_: open_homesaves_dialog(
                self, self.daemon, self.toast, on_done=self.refresh_all, initial=self._hs_info
            ),
        )
        self.hs_status_row.add_suffix(hs_btn)
        self.hs_grp.add(self.hs_status_row)
        page.add(self.hs_grp)

        return self._wrap_page(page)

    # ======================================================================
    # Final Step: Completion Summary
    # ======================================================================
    def _build_finish_step(self) -> Gtk.Widget:
        page = Adw.PreferencesPage()

        hero_grp = Adw.PreferencesGroup()
        hero = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, margin_top=8, margin_bottom=8)
        icon = Gtk.Image.new_from_icon_name("emblem-ok-symbolic")
        icon.set_pixel_size(56)
        icon.add_css_class("success")
        title = Gtk.Label(label="You're All Set!")
        title.add_css_class("title-1")
        sub = Gtk.Label(
            label="Here's a summary of your setup. You can change any of these or install additional tools anytime in Settings, "
                  "or open USB Creator in the sidebar to flash a pre-seeded Mudos OS stick.",
            wrap=True,
            justify=Gtk.Justification.CENTER,
        )
        sub.add_css_class("dim-label")
        hero.append(icon)
        hero.append(title)
        hero.append(sub)
        hero_grp.add(hero)
        page.add(hero_grp)

        self.summary_grp = Adw.PreferencesGroup(title="Configuration Summary")
        self._summary_rows: dict[str, tuple[Adw.ActionRow, Gtk.Image]] = {}
        for key, label in (
            ("steam", "Desktop Steam"),
            ("stores", "Epic Games &amp; GOG"),
            ("metadata", "Artwork &amp; Game Info (optional keys)"),
            ("retro", "RomM &amp; RetroAchievements"),
            ("extras", "LSFG-VK &amp; MangoHud"),
            ("homesaves", "Home Server Save Backups"),
        ):
            row = Adw.ActionRow(title=label, subtitle="Checking…")
            img = Gtk.Image.new_from_icon_name("content-loading-symbolic")
            row.add_prefix(img)
            self._summary_rows[key] = (row, img)
            self.summary_grp.add(row)
        page.add(self.summary_grp)

        return self._wrap_page(page)

    # ======================================================================
    # Navigation
    # ======================================================================
    def _go(self, idx: int) -> None:
        steps = self._active_steps()
        idx = max(0, min(len(steps) - 1, idx))
        self._step_idx = idx
        key, _label = steps[idx]
        self.stack.set_visible_child_name(key)
        if key == "install":
            self._refresh_install_step()
        elif key == "stores" or key == "extras":
            self._apply_feature_visibility()
            self.refresh_all()
        elif key == "finish":
            self._refresh_summary()
        self._update_nav_chrome()

    def _on_next(self) -> None:
        steps = self._active_steps()
        if self._step_idx >= len(steps) - 1:
            self._complete()
        else:
            self._go(self._step_idx + 1)

    def _update_nav_chrome(self) -> None:
        steps = self._active_steps()
        total = len(steps)
        idx = max(0, min(total - 1, self._step_idx))
        self._step_idx = idx
        key, label = steps[idx]
        self.win_title.set_subtitle(f"Step {idx + 1} of {total} · {label}")
        self.progress.set_fraction((idx + 1) / total)
        self.step_label.set_text(f"{idx + 1} of {total}")
        self.back_btn.set_visible(idx > 0)

        is_last = idx == total - 1
        if key == "install":
            miss_b, miss_p = missing_for_features(self._selected)
            has_missing = bool(miss_b or miss_p)
            busy = self._installing_bundled or self._installing_pkgs
            self.next_btn.set_label("Next")
            self.next_btn.set_sensitive((not has_missing) and (not busy))
            self.next_btn.set_tooltip_text(
                "Install the missing services above, or click 'Set Up Later' to continue"
                if has_missing
                else ""
            )
            self.skip_step_btn.set_label("Set Up Later")
            self.skip_step_btn.set_visible(has_missing and not busy)
        elif key == "select":
            self.next_btn.set_label("Next")
            self.next_btn.set_sensitive(True)
            self.next_btn.set_tooltip_text("")
            self.skip_step_btn.set_visible(False)
        else:
            self.next_btn.set_label("Open Mudos Launcher" if is_last else "Next")
            self.next_btn.set_sensitive(True)
            self.next_btn.set_tooltip_text("")
            self.skip_step_btn.set_label("Skip for Now")
            self.skip_step_btn.set_visible(not is_last)

    def _complete(self) -> None:
        prefs = load_prefs()
        prefs["enabled_features"] = sorted(self._selected)
        save_prefs(prefs)
        self.daemon.call("library.refresh", {})
        self._on_finish()

    # ======================================================================
    # Actions & Daemon Callbacks
    # ======================================================================
    def _open_games_folder(self) -> None:
        d = Path.home() / "Games" / "Inbox"
        d.mkdir(parents=True, exist_ok=True)
        open_url(d.as_uri(), self)

    def _mark_dirty(self, field: str) -> None:
        if not self._guard:
            self._dirty_keys.add(field)

    def _set_masked_if_saved(self, row: Adw.EntryRow, saved: bool, field: str, base_title: str) -> None:
        self._guard = True
        row.set_title(f"{base_title} (Saved ✓)" if saved else base_title)
        if saved and field not in self._dirty_keys:
            row.set_text(MASK_SENTINEL)
        elif not saved and row.get_text() == MASK_SENTINEL:
            row.set_text("")
        self._guard = False

    def _connect_social(self, network: str) -> None:
        """Discord's device flow / Fluxer's handoff: a dialog shows the code and
        closes by itself once the daemon reports the network signed in."""
        if network == "fluxer" and social_row_state(self._social, "fluxer")["signed_in"]:
            self.daemon.call("social.signOut", {"network": "fluxer"},
                             lambda *_: self.daemon.call("social.overview", {}, self._on_social_status))
            return
        open_social_signin_dialog(
            self, self.daemon, network, self.toast,
            on_done=lambda: self.daemon.call("social.overview", {}, self._on_social_status))

    def _client_sign_in(self, provider: str) -> None:
        """Ubisoft Connect's / Battle.net's Windows client signs in once. Its
        sign-in page opens in Mudos's own window (watch_game_links)."""
        self.toast("Opening the launcher's sign-in window… It closes by itself once you are signed in.")
        self._runtime_btns[provider].set_sensitive(False)

        def done(_r, err) -> None:
            if err:
                self.toast(_esc(str(err)))
            self.daemon.call("library.providers", {}, self._on_providers)

        self.daemon.call("library.clientSignIn", {"provider": provider}, done)

    def _on_daemon_notification(self, method: str, params) -> bool:
        if method == "social.changed" and isinstance(params, dict):
            self._on_social_status(params, None)
        elif method == "signin.failed" and isinstance(params, dict) and params.get("provider") in ("discord", "fluxer"):
            self.daemon.call("social.overview", {}, self._on_social_status)
        elif method == "provider.changed" and isinstance(params, dict) and params.get("id"):
            self._on_providers([params], None)
        elif method == "game.authConfirmed" or (method == "game.state" and params is None):
            self._runtime_busy = None
            self._show_runtime_rows()
            self.daemon.call("library.providers", {}, self._on_providers)   # a runtime signed in / closed
        elif method == "game.state" and isinstance(params, dict):
            # A runtime signing in: its stage on its row (P10).
            self._runtime_busy = params
            self._show_runtime_rows()
        return False  # GLib.idle_add: run once

    def _show_runtime_rows(self) -> None:
        busy = getattr(self, "_runtime_busy", None)
        for pid, row in getattr(self, "_runtime_rows", {}).items():
            st = runtime_row_state({"id": pid, **(self._providers.get(pid) or {})}, busy)
            row.set_subtitle(_esc(st["subtitle"]))
            self._runtime_btns[pid].set_label(st["label"])
            self._runtime_btns[pid].set_sensitive(st["sensitive"])

    def _on_social_status(self, r, err) -> None:
        if err or not isinstance(r, dict) or not hasattr(self, "_social_rows"):
            return
        self._social = r
        any_shown = False
        for nid, _title, _desc in SOCIAL_NETWORKS:
            st = social_row_state(r, nid)
            row, btn = self._social_rows[nid], self._social_btns[nid]
            # No entry: this build has no helper for it (Discord), so it is not offered.
            row.set_visible(st["visible"])
            any_shown = any_shown or st["visible"]
            if st["visible"]:
                row.set_subtitle(_esc(st["subtitle"]))
                btn.set_label(st["label"])
                btn.set_sensitive(st["sensitive"])
        self.social_grp.set_visible(any_shown)

    def _clear_steam_key(self) -> None:
        self._dirty_keys.discard("steam_key")
        self._guard = True
        self.steam_key_row.set_text("")
        self._guard = False
        self.daemon.call(
            "steamDesktop.configure",
            {"apiKey": "", "steamId": self.steam_id_row.get_text().strip()},
            lambda r, err: (self.toast(err or "Cleared Steam Web API key"), self._on_steam_status(r, err)),
        )

    def _save_steam(self) -> None:
        raw_key = self.steam_key_row.get_text().strip()
        params: dict[str, str] = {"steamId": self.steam_id_row.get_text().strip()}
        if raw_key != MASK_SENTINEL:
            params["apiKey"] = raw_key
        self._dirty_keys.discard("steam_key")
        self.daemon.call(
            "steamDesktop.configure",
            params,
            lambda r, err: (
                self.toast(err or "Desktop Steam settings saved"),
                self._on_steam_status(r, err),
            ),
        )

    def _save_metadata(self) -> None:
        params: dict[str, str] = {}
        v_id = self.igdb_id_row.get_text().strip()
        v_sec = self.igdb_secret_row.get_text().strip()
        v_sgdb = self.sgdb_key_row.get_text().strip()
        if v_id and v_id != MASK_SENTINEL:
            params["igdbClientId"] = v_id
        if v_sec and v_sec != MASK_SENTINEL:
            params["igdbClientSecret"] = v_sec
        if v_sgdb and v_sgdb != MASK_SENTINEL:
            params["sgdbKey"] = v_sgdb
        if not params:
            self.toast("Saved keys are already up to date (edit a field to replace, or click Next)")
            return
        self.meta_save_btn.set_sensitive(False)
        self.meta_save_row.set_subtitle("Verifying keys with SteamGridDB / IGDB…")

        def done(r, err) -> None:
            self.meta_save_btn.set_sensitive(True)
            if err:
                self.toast(err)
                self.meta_save_row.set_subtitle(_esc(f"Verification failed: {err}"))
                return
            self.toast("Metadata keys verified and saved!")
            self._dirty_keys.difference_update({"sgdb", "igdb_id", "igdb_secret"})
            self._on_meta_status(r, None)

        self.daemon.call("metadata.setKeys", params, done)

    def _save_ra(self) -> None:
        user = self.ra_user_row.get_text().strip()
        pwd = self.ra_pass_row.get_text()
        raw_key = self.ra_key_row.get_text().strip()
        key = "" if raw_key == MASK_SENTINEL else raw_key
        if not user:
            self.toast("Enter your RetroAchievements username first")
            return
        self.ra_save_btn.set_sensitive(False)
        self.ra_status_row.set_subtitle("Verifying with RetroAchievements…")

        def done(r, err) -> None:
            self.ra_save_btn.set_sensitive(True)
            if err:
                self.toast(err)
                self.ra_status_row.set_subtitle(_esc(f"Sign-in failed: {err}"))
                return
            self.toast("RetroAchievements verified and saved!")
            self.ra_pass_row.set_text("")
            self._dirty_keys.discard("ra_key")
            self._on_ra_status(r, None)

        self.daemon.call("achievements.retroSignIn", {"username": user, "password": pwd, "apiKey": key}, done)

    def _on_steam_status(self, r, err) -> None:
        if err or not isinstance(r, dict):
            return
        self._steam_info = r
        libs = r.get("libraries") or []
        has_key = bool(r.get("hasApiKey"))
        if r.get("installed"):
            who = r.get("personaName") or r.get("steamId") or "Detected"
            key_str = " · Web API key saved ✓" if has_key else " · Installed games auto-detected"
            self.steam_status_row.set_subtitle(_esc(f"{who} · {len(libs)} library folder(s){key_str}"))
        else:
            self.steam_status_row.set_subtitle("Desktop Steam not found — install Steam to manage Steam games")
        if r.get("steamId") and not self.steam_id_row.get_text():
            self.steam_id_row.set_text(str(r["steamId"]))
        self._set_masked_if_saved(self.steam_key_row, has_key, "steam_key", "Steam Web API Key (optional)")
        if self._active_steps()[self._step_idx][0] == "finish":
            self._refresh_summary()

    def _on_providers(self, r, err) -> None:
        if err or not isinstance(r, list):
            return
        for p in r:
            pid = str(p.get("id") or "")
            self._providers[pid] = p
            if pid in self._prov_rows:
                row = self._prov_rows[pid]
                btn = self._prov_btns[pid]
                if pid == "romm":
                    acc = p.get("account")
                    if not p.get("available"):
                        row.set_subtitle(_esc(str(p.get("reason") or "Unavailable")))
                        btn.set_sensitive(False)
                    elif acc:
                        row.set_subtitle(_esc(f"Connected as {acc.get('name', 'Signed in')}"))
                        btn.set_label("Reconnect")
                        btn.set_sensitive(True)
                    else:
                        row.set_subtitle("Ready to connect")
                        btn.set_label("Connect")
                        btn.set_sensitive(True)
                else:
                    st = store_row_state(p)
                    row.set_subtitle(_esc(st["subtitle"]))
                    btn.set_label(st["label"])
                    btn.set_sensitive(st["sensitive"])
            if pid in getattr(self, "_runtime_rows", {}):
                self._show_runtime_rows()
        if self._active_steps()[self._step_idx][0] == "finish":
            self._refresh_summary()

    def _on_meta_status(self, r, err) -> None:
        if err or not isinstance(r, dict):
            return
        self._meta_info = r
        has_igdb = bool(r.get("igdb"))
        has_sgdb = bool(r.get("sgdb"))
        igdb = "IGDB saved ✓" if has_igdb else "IGDB not set"
        sgdb = "SteamGridDB saved ✓" if has_sgdb else "SteamGridDB not set"
        self.meta_save_row.set_subtitle(_esc(f"{sgdb} · {igdb}"))
        self._set_masked_if_saved(self.sgdb_key_row, has_sgdb, "sgdb", "SteamGridDB API Key")
        self._set_masked_if_saved(self.igdb_id_row, has_igdb, "igdb_id", "IGDB Client ID")
        self._set_masked_if_saved(self.igdb_secret_row, has_igdb, "igdb_secret", "IGDB Client Secret")
        if self._active_steps()[self._step_idx][0] == "finish":
            self._refresh_summary()

    def _on_ra_status(self, r, err) -> None:
        if err or not isinstance(r, dict):
            return
        self._ra_info = r
        user = r.get("username") or ""
        has_key = bool(r.get("apiKey"))
        if user:
            parts = [f"Signed in as {user}"]
            if has_key:
                parts.append("API key saved ✓")
            self.ra_status_row.set_subtitle(_esc(" · ".join(parts)))
            if not self.ra_user_row.get_text():
                self.ra_user_row.set_text(str(user))
        else:
            self.ra_status_row.set_subtitle("Not configured")
        self._set_masked_if_saved(self.ra_key_row, has_key, "ra_key", "Web API Key")
        if self._active_steps()[self._step_idx][0] == "finish":
            self._refresh_summary()

    def _on_fg_status(self, r, err) -> None:
        if err or not isinstance(r, dict):
            return
        self._fg_info = r
        self._guard = True
        s = r.get("settings") or {}
        self.fg_status_row.set_subtitle(_esc(r.get("reason") or "Ready (lsfg-vk layer + lsfg-vk.dll detected)"))
        self.fg_switch.set_active(bool(s.get("enabled")))
        mult = int(s.get("multiplier") or 2)
        self.fg_mult.set_selected({2: 0, 3: 1, 4: 2}.get(mult, 0))
        self.fg_perf.set_active(bool(s.get("performance", True)))
        self._guard = False
        if self._active_steps()[self._step_idx][0] == "finish":
            self._refresh_summary()

    def _on_fg_change(self, *_args) -> None:
        if self._guard:
            return
        mult = (2, 3, 4)[self.fg_mult.get_selected()]
        self.daemon.call(
            "framegen.set",
            {"enabled": self.fg_switch.get_active(), "multiplier": mult, "performance": self.fg_perf.get_active()},
            lambda r, err: (self.toast(err or f"Frame generation updated ({mult}×)"), self._on_fg_status(r, err)),
        )

    def _on_po_status(self, r, err) -> None:
        if err or not isinstance(r, dict):
            return
        self._po_info = r
        self._guard = True
        lvl = max(0, min(4, int(r.get("level") or 0)))
        self.po_combo.set_selected(lvl)
        self._guard = False
        if self._active_steps()[self._step_idx][0] == "finish":
            self._refresh_summary()

    def _on_po_change(self, row, _pspec) -> None:
        if self._guard:
            return
        lvl = row.get_selected()
        self.daemon.call(
            "perfoverlay.set",
            {"level": lvl, "liveOnly": False},
            lambda r, err: (
                self.toast(err or f"Performance overlay default: {PERF_NAMES[lvl]}"),
                self._on_po_status(r, err),
            ),
        )

    def _on_hs_status(self, r, err) -> None:
        if err or not isinstance(r, dict):
            return
        self._hs_info = r
        if r.get("on"):
            self.hs_status_row.set_subtitle(_esc(f"Connected to {r.get('host', '')} ({r.get('folder', '')})"))
        elif not r.get("available", True):
            self.hs_status_row.set_subtitle("Missing Ludusavi or rclone — install them in Step 2 or via Settings")
        else:
            self.hs_status_row.set_subtitle("Not configured")
        if self._active_steps()[self._step_idx][0] == "finish":
            self._refresh_summary()

    def _set_summary(self, key: str, ok: bool, detail: str) -> None:
        row, img = self._summary_rows[key]
        row.set_subtitle(_esc(detail))
        img.remove_css_class("success")
        img.remove_css_class("dim-label")
        if ok:
            img.set_from_icon_name("emblem-ok-symbolic")
            img.add_css_class("success")
        else:
            img.set_from_icon_name("go-next-symbolic")
            img.add_css_class("dim-label")

    def _refresh_summary(self) -> None:
        st = self._steam_info
        if st.get("installed"):
            libs = len(st.get("libraries") or [])
            who = st.get("personaName") or "Desktop Steam"
            extra = " + Web API backlog enabled" if st.get("hasApiKey") else " (installed games only)"
            self._set_summary("steam", True, f"{who} · {libs} library folder(s){extra}")
        else:
            self._set_summary("steam", False, "Not detected — install Steam anytime to enable")

        connected = []
        for pid, name, _desc in DESKTOP_STORES:
            acc = (self._providers.get(pid) or {}).get("account")
            if acc:
                connected.append(f"{name} ({acc.get('name', 'connected')})")
        self._set_summary(
            "stores",
            bool(connected),
            " · ".join(connected) if connected else "Skipped — sign in anytime in Settings",
        )

        m = self._meta_info
        m_parts = []
        if m.get("sgdb"):
            m_parts.append("SteamGridDB active")
        if m.get("igdb"):
            m_parts.append("IGDB active")
        self._set_summary(
            "metadata",
            bool(m_parts),
            " · ".join(m_parts) if m_parts else "Skipped — add keys anytime in Settings",
        )

        r_parts = []
        if (self._providers.get("romm") or {}).get("account"):
            r_parts.append("RomM connected")
        if self._ra_info.get("username"):
            r_parts.append(f"RetroAchievements ({self._ra_info['username']})")
        self._set_summary(
            "retro",
            bool(r_parts),
            " · ".join(r_parts) if r_parts else "Local ROMs ready (~/Games/Inbox) · RomM/RA skipped",
        )

        fg_s = self._fg_info.get("settings") or {}
        fg_txt = f"LSFG-VK default {fg_s.get('multiplier', 2)}×" if fg_s.get("enabled") else "LSFG-VK per-game"
        po_lvl = max(0, min(4, int(self._po_info.get("level") or 0)))
        self._set_summary("extras", True, f"{fg_txt} · MangoHud default: {PERF_NAMES[po_lvl]}")

        if self._hs_info.get("on"):
            self._set_summary("homesaves", True, f"SFTP backup active ({self._hs_info.get('host', '')})")
        else:
            self._set_summary("homesaves", False, "Skipped — configure anytime in Settings")
