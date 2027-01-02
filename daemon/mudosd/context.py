"""Shared service handles, passed explicitly instead of module globals."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .prefetch import Prefetch
    from .achievements import Achievements
    from .web import Web
    from .compat import CompatibilityService
    from .saves import CloudSaves
    from .companion import Companion
    from .remote import RemoteAccess
    from .updates import Updates
    from .db import Database
    from .framegen import FrameGen
    from .gamepad_profiles import GamepadProfiles
    from .jobs import JobQueue
    from .launcher import Launcher
    from .library import Library
    from .metadata import Metadata
    from .mods import Mods
    from .paths import Paths
    from .perfoverlay import PerfOverlay
    from .rpc import RpcServer
    from .runners import RunnerManager
    from .seed import SeedService
    from .social import Social
    from .storage import StorageManager
    from .streaming import Streaming
    from .system import System
    from .tuning_db import TuningDatabase


@dataclass
class Context:
    paths: "Paths"
    db: "Database"
    rpc: "RpcServer"
    mode: str = "console"       # "console" | "desktop"
    profile: str = "pc"         # "pc" | "bc250" | "handheld" | "desktop"
    jobs: "JobQueue" = field(init=False)
    launcher: "Launcher" = field(init=False)
    library: "Library" = field(init=False)
    mods: Mods = field(init=False)
    metadata: "Metadata" = field(init=False)
    framegen: "FrameGen" = field(init=False)
    prefetch: "Prefetch" = field(init=False)
    perfoverlay: "PerfOverlay" = field(init=False)
    gamepad: "GamepadProfiles" = field(init=False)
    system: "System" = field(init=False)
    streaming: "Streaming" = field(init=False)
    social: "Social" = field(init=False)
    companion: "Companion" = field(init=False)
    remote: "RemoteAccess" = field(init=False)
    updates: "Updates" = field(init=False)
    web: "Web" = field(init=False)
    achievements: "Achievements" = field(init=False)
    saves: "CloudSaves" = field(init=False)
    seed: "SeedService" = field(init=False)
    storage: "StorageManager" = field(init=False)
    runners: "RunnerManager" = field(init=False)
    compat: "CompatibilityService" = field(init=False)
    tuning: "TuningDatabase" = field(init=False)
