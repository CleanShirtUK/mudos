"""Games from Flathub, described by recipes (``recipes/flatpak/*.toml``):
installed per-user with ``flatpak install --user``, started with
``flatpak run``. Listed beside the other PC stores, as "Flatpak"."""

from __future__ import annotations

import logging
import shutil

from .. import flatpak_layers, procutil, recipes
from ..recipes import Recipe
from .base import LaunchSpec, Provider, ProviderError

log = logging.getLogger("mudosd.flatpak")

FLATHUB_ICON = "https://dl.flathub.org/repo/appstream/x86_64/icons/128x128/{}.png"


class FlatpakProvider(Provider):
    id = "flatpak"
    name = "Flatpak"
    kind = "store"

    def __init__(self, ctx) -> None:
        super().__init__(ctx)
        self.recipes: dict[str, Recipe] = {}

    async def available(self) -> tuple[bool, str]:
        if not shutil.which("flatpak"):
            return False, "Flatpak is not installed"
        return True, ""

    # ---- catalogue ---------------------------------------------------------
    async def catalogue(self) -> list[dict]:
        self.recipes = recipes.load_flatpaks()
        installed = await self._installed()
        return [{
            "key": r.id, "title": r.title, "platform": "linux",
            "installed": r.flatpak in installed,
            "art": {"icon": FLATHUB_ICON.format(r.flatpak), **r.art},
            "extra": {"description": r.description, "flatpak": r.flatpak},
        } for r in self.recipes.values()]

    async def _installed(self) -> set[str]:
        try:
            out = await procutil.run(["flatpak", "list", "--user", "--app", "--columns=application"])
        except procutil.CommandError as err:
            log.warning("flatpak list failed: %s", err)
            return set()
        return {line.strip() for line in out.splitlines() if line.strip()}

    def _recipe(self, game: dict) -> Recipe:
        if not self.recipes:
            self.recipes = recipes.load_flatpaks()
        try:
            return self.recipes[game["key"]]
        except KeyError:
            raise ProviderError(f"no recipe for {game['title']}") from None

    # ---- install / uninstall -------------------------------------------------
    async def install(self, game: dict, job) -> None:
        recipe = self._recipe(game)
        job.update(stage="Downloading", progress=-1, force=True)

        def on_line(line: str) -> None:
            if (value := procutil.percent(line)) is not None:
                job.update(progress=value)

        await procutil.stream(["flatpak", "install", "--user", "--noninteractive", "-y",
                               "flathub", recipe.flatpak], on_line)
        await flatpak_layers.ensure_mangohud(recipe.flatpak)   # the performance overlay

    async def uninstall(self, game: dict) -> None:
        await procutil.run(["flatpak", "uninstall", "--user", "--noninteractive", "-y",
                            self._recipe(game).flatpak])

    # ---- launch ------------------------------------------------------------
    async def launch(self, game: dict) -> LaunchSpec:
        recipe = self._recipe(game)
        return LaunchSpec(["flatpak", "run", recipe.flatpak, *recipe.args], {})
