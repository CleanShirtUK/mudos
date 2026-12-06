"""Shared service handles, passed explicitly instead of module globals."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .db import Database
    from .framegen import FrameGen
    from .jobs import JobQueue
    from .launcher import Launcher
    from .library import Library
    from .metadata import Metadata
    from .paths import Paths
    from .rpc import RpcServer


@dataclass
class Context:
    paths: "Paths"
    db: "Database"
    rpc: "RpcServer"
    jobs: "JobQueue" = field(init=False)
    launcher: "Launcher" = field(init=False)
    library: "Library" = field(init=False)
    metadata: "Metadata" = field(init=False)
    framegen: "FrameGen" = field(init=False)
