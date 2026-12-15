"""Gamescope app ids, as the console's shell gives them (shell/src/gamescope.cpp).

The shell tags each window a game opens with the game's app id (the X
property STEAM_GAME) and asks gamescope to show that id. A program that tags
its own windows must use the same id, or gamescope keeps the console in front.
"""

STEAM_CLIENT_APP_ID = 769
HOME_APP_ID = 0x6D756400     # "mud\0": the console's own windows


def app_id_for(game_id: str) -> int:
    """Gamescope::appIdFor: FNV-1a over the id's UTF-16 code units, 31 bits."""
    if game_id == "system:steam-client":
        return STEAM_CLIENT_APP_ID
    data = game_id.encode("utf-16-le")
    h = 2166136261
    for i in range(0, len(data), 2):
        h = ((h ^ int.from_bytes(data[i:i + 2], "little")) * 16777619) & 0xFFFFFFFF
    h &= 0x7FFFFFFF
    return h + 1000 if h in (0, HOME_APP_ID) else h
