# Console Mod Store coverage

The Mod Store uses the catalogue for the installed copy of a game.
The home page offers **Search mods**, **All mods**, **Manage installed mods**
and the mod types reported by each source, with package counts where available.
Games with zero or one category open the all-mods list directly. Press B to
return to the home actions. Browse and search both offer **Load more** when
a source has another page. If a source is unavailable, its retry row appears
alongside results from the other sources.

Highlighting a mod shows its description, preview, author, category, source,
version and status. Press A for the full mod detail page. Use the d-pad to
move between the description and actions, up/down to scroll the description,
and LB/RB to cycle screenshots. **View full screen** opens the current image.
The detail page offers compatible files, installation, updates and uninstallation
through the existing per-game mod profile. Back returns to the highlighted mod
and then to its category or search action. Both Liquid and Blades use this flow.

The catalogue metadata and RPC changes are in `2517124` on `dev`, and the
console browsing and detail page are in `f441252`. The full daemon suite
(524 tests), Python checks and the shell reconfigure/build passed locally.
The signed-in Workshop session, image loading and controller navigation still
need console UAT.

| Source | Console coverage |
|---|---|
| Fusion Fix | Supported PC overlay games (including store installs and manually added `local` PC games, `.iso` installers included) match `fusionfix.io`'s public `search.json` (`fusionfix` and `wfp` PC entries only; `snippets` and console-fork zips are skipped). Appears first with one-click installation, HTTPS redirect host checks (`fusionfix.io`, `blob.core.windows.net`, `github.com`, `githubusercontent.com`), exact size + SHA-256 verification from `ff-dev-info`, showcase previews, and automatic Windows proxy DLL overrides (`WINEDLLOVERRIDES`). |
| Steam Workshop | Console Steam installations use Workshop through the signed-in Aurelia session. Results and install or removal requests are checked against the Steam app ID. Availability depends on the game publishing items to Workshop. The category list uses tags from the first browse page because Aurelia does not provide game-wide tag facets. Tag counts are therefore unknown. Full descriptions and additional preview images come from `workshop show` on supported Aurelia versions. |
| GameBanana | Supported emulator and managed PC installations use verified game IDs for known platform or edition splits. Breath of the Wild uses Wii U game ID `5866` or Switch game ID `6386`. Tears of the Kingdom uses Switch game ID `7617`. Other titles use exact titles and recognized platform qualifiers. An ambiguous match displays **No supported catalogue for this game** if there is no other mapped source. GameBanana root categories filter the game catalogue by category ID. Descriptions and full-resolution screenshots reuse the cached profile used for compatibility checks. |
| Thunderstore | Windows overlay installations of Inscryption and Cult of the Lamb use their respective BepInEx communities. The store lists non-deprecated packages, supports category counts and filtering, and displays package icons and descriptions. The installer stages the verified game-specific loader packs at the game root and installs standard BepInEx plugins, configuration and patchers through the overlay. |

GameBanana checks filenames, sizes, checksums and malware status before it
offers a download. Listings with only formats such as RAR or BNP show
**No compatible downloads**. A failed file check can be retried by selecting
the listing. The installer rechecks GameBanana ownership and file metadata
and validates the archive and game-specific paths after download. A ZIP
can still require a game version or mod manager the console does not support.

Overlay mods (`daemon/mudosd/mods.py`) use `bwrap --dev-bind / / --overlay-src ... --overlay ...`
so `/dev/null`, GPU and input device nodes remain accessible inside Wine/Proton
and `pressure-vessel`. For manually installed `local` PC games (including
prefix-installed `.iso` titles), `local.py` publishes `extra["modPath"]`
pointing directly at the game executable's directory so overlays and Windows
ASI-loader DLL overrides (`binkw32`, `d3d8`, `d3d9`, `d3d11`, `ddraw`,
`dinput8`, `dsound`, `msacm32`, `msvfw32`, `version`, `vorbisfile`, `winhttp`,
`winmm`, `xlive`) match case-insensitively at the real game root.

Thunderstore now uses its gzip-compressed package listing index (`c16a08c` on `dev`) and streams
one JSON record at a time into an on-disk SQLite catalogue. If the shard
endpoint is unavailable, the original package endpoint is streamed into the
same format. Successful snapshots are cached for 15 minutes, with all
version/dependency metadata retained for installation. The versioned index
also stores package categories and HTTPS icons. Existing older indexes rebuild
on the next access. Search and browse read pages from the database. An
interrupted or oversized refresh never publishes a partial catalogue. A single record is bounded to 16 MiB of
characters, a snapshot to 512 MiB on disk and a fetch pass to four minutes.

On 2026-12-18 the public catalogue check loaded 52,519 Lethal Company packages
(237.9 MiB on disk, 11.9 seconds) and 15,512 Valheim packages (123.4 MiB,
5.0 seconds). The local Python process peaked at 93.3 MiB RSS, including
both catalogues; no packages were truncated. Subnautica loaded 117 packages.
This verifies the large-catalogue path independently of game ownership.

Installation coverage remains gated by the following game-specific work.

- Lethal Company currently uses `BepInEx-BepInExPack` 5.4.2305 and Valheim
  uses `denikson-BepInExPack_Valheim` 5.4.2360 (the similarly named BepInEx
  test pack is unsuitable). Mudos's Steam game path currently exposes
  Workshop and does not apply the managed PC mod overlay. Enabling these
  catalogue sources for Steam or native Valheim needs an owner decision on
  Steam overlay support and a real launch/restore check.
- Subnautica's `Subnautica_Modding-BepInExPack` 5.4.2305 is distinct from
  the deprecated `BepInExPack_Subnautica` 5.4.1901 and the experimental pack.
  Legacy mods also use QModManager and SMLHelper, which need their own
  dependency and layout rules. The existing library game model has no
  reliable current-versus-legacy branch marker shared across stores.
  Enabling the community requires an installed-build/branch fixture and
  compatible dependency checks to avoid mixing the loaders. See the
  [Subnautica loader packages](https://thunderstore.io/c/subnautica/p/Subnautica_Modding/?section=mods)
  and [QModManager](https://thunderstore.io/c/subnautica/p/Subnautica_Modding/QModManager/).
- The native Linux BepInEx loader uses an executable-specific run script
  and native library injection, separate from the existing Windows shim
  override. It needs a verified Linux game executable/architecture,
  loader-pack layout and a real launch showing BepInEx logs, plus overlay
  removal and save checks. See the [BepInEx Linux installation guide](https://docs.bepinex.dev/master/articles/user_guide/installation/unity_mono.html).


## Separate integrations

- **Nexus Mods.** Skyrim Special Edition and Stardew Valley have substantial
  Nexus catalogues. An integration needs edition-aware game IDs, Nexus
  authentication and download approvals for the applicable account tier,
  and game-specific installation. For example, Skyrim Special Edition
  needs plugin load order and Stardew Valley mods commonly require SMAPI.
  [Nexus API terms](https://help.nexusmods.com/article/114-api-acceptable-use-policy),
  [Nexus API reference](https://graphql.nexusmods.com/),
  [Stardew Valley catalogue](https://www.nexusmods.com/stardewvalley/mods/top).
- **mod.io.** SnowRunner and Baldur’s Gate 3 have in-game mod browsers.
  Console Mod Store support would need game-specific API access,
  authentication, platform filters and subscription handling, plus each
  game's installation or activation flow. Players can use the games'
  own mod browsers where available.
  [SnowRunner mod.io support](https://support.mod.io/hc/en-us/articles/9172032049039-How-do-I-use-mods-in-SnowRunner),
  [Baldur’s Gate 3 mod guide](https://baldursgate3.game/mods-how-to/).
