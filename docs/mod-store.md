# Console Mod Store coverage

The Mod Store uses the catalogue for the installed copy of a game. Browse
and search both offer **Load more** when a source has another page. If a
source is unavailable, its retry row appears alongside results from the
other sources.

| Source | Console coverage |
|---|---|
| Steam Workshop | Console Steam installations use Workshop through the signed-in Aurelia session. Results and install or removal requests are checked against the Steam app ID. Availability depends on the game publishing items to Workshop. |
| GameBanana | Supported emulator and managed PC installations use verified game IDs for known platform or edition splits. Breath of the Wild uses Wii U game ID `5866` or Switch game ID `6386`. Tears of the Kingdom uses Switch game ID `7617`. Other titles use exact titles and recognized platform qualifiers. An ambiguous match displays **No supported catalogue for this game** if there is no other mapped source. |
| Thunderstore | Windows overlay installations of Inscryption and Cult of the Lamb use their respective BepInEx communities. The store lists non-deprecated packages. The installer stages the verified game-specific loader packs at the game root and installs standard BepInEx plugins, configuration and patchers through the overlay. |

GameBanana checks filenames, sizes, checksums and malware status before it
offers a download. Listings with only formats such as RAR or BNP show
**No compatible downloads**. A failed file check can be retried by selecting
the listing. The installer rechecks GameBanana ownership and file metadata
and validates the archive and game-specific paths after download. A ZIP
can still require a game version or mod manager the console does not support.

The Thunderstore catalogue is broader than the standard BepInEx layouts
the overlay installer understands. Other communities need a review of
loader packs, game versions and dependency layouts before they can be
enabled. Lethal Company and Valheim exceeded the current catalogue
download limit in the coverage check. Subnautica has separate current and
legacy loader packages and needs a game-version and dependency check
before enabling it. Native Linux loader setup also requires separate
work. [Cult of the Lamb loader pack](https://thunderstore.io/c/cult-of-the-lamb/p/BepInEx/BepInExPack_CultOfTheLamb/),
[Subnautica loader packages](https://thunderstore.io/c/subnautica/p/Subnautica_Modding/).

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
