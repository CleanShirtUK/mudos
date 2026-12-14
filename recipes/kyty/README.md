# Kyty starting choices (BC-250)

`<title id>/` mirrors `~/.config/KytyPS5-Native/` for one PS5 game: the files Kyty's
`kytyps5-run.sh` reads (`env/`, `menu/`, `present-mode/`, `vblank/`, and
`patches/<id>.xml.enabled`, the names of the shipped PS Patch System patches to turn on).

Mudos copies each one in when a game starts (`KytyPs5Provider._seed_choices`) unless the
player has a file of their own there: a copy nobody edited follows later versions of these
files, an edited one (Kyty's in-game menu writes `menu/`) is left alone.

PPSA38500 (Grand Theft Auto VI 01.002.001) follows a BC-250 player's tuned setup
(r/BC250Gaming, 2026-12): FSR 3 frame generation over the game's own TAA, flip rate 0,
Fifo at 60 Hz, Kyty's real-time game threads, and the shipped patches they ran that Kyty
carries. Not carried by Kyty, so not here: no motion blur, no bloom, no camera shake,
HSgod's low BVH and low volumetrics. First person is left off (a preference).
