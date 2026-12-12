# Mudos OS Builds (`builds/`)

All three full-distribution hardware builds are based on **CachyOS** and share the same `daemon/mudosd`, `shell/` (Qt6 Gamescope UI), `recipes/`, and `builds/common/mudos-seed-apply` first-boot seed consumer:

- `builds/common/` — Shared CachyOS base profile, Limine + Btrfs Snapper rollback integration, and `mudos-seed-apply.service` (consumes `MUDOS-SEED` created by `mudos-desktop`).
- `builds/pc/` — **Standard PC Build** (generic x86_64 PCs with AMD/Intel/NVIDIA GPU support and working suspend).
- `builds/bc250/` — **ASRock BC-250 Build** (BC-250 patched kernel, `bc250-cu-live-manager`, `bc250-smu-oc`, `cyan-skillfish-governor-smu`, `bc250-fancurve`, `bc250memcfg`, automated stress tests & native tuning UI).
- `builds/handheld/` — **Handheld Build (Steam Deck)** (`jupiter-hw-support`, `jupiter-fan-control`, `InputPlumber`, `scx_lavd`, Gamescope orientation & touch UI + TDP/brightness controls).
