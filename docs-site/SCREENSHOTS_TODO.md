# Documentation screenshot checklist

## Captured at 1920×1080 from the built shell

These captures use `MUDOS_READONLY=1`, `MUDOS_PREVIEW_SHOTS`, `QT_QUICK_BACKEND=rhi` and isolated sample JSON-RPC data. Game art and the Guide backdrop were retrieved from Steam's public artwork service for the example titles. Pairing information, account state, entitlement status, update versions and BC-250 temperature values are examples. The screenshots illustrate the actual UI. They are not evidence of live sign-in, download, multiplayer or tuning tests.

- [x] Liquid Home (`home-liquid.webp`)
- [x] Blades Home (`home-blades.webp`), offscreen rendering
- [x] Library (`library.webp`)
- [x] Ready to install, Remade classics (`available.webp`)
- [x] Ready to install, EA app games with Game Pass and Unsupported badges (`available-badges.webp`)
- [x] Game details with Play, Mods and Install Northstar (`game-detail.webp`)
- [x] Guide (`guide.webp`) and controller diagram (`controls.webp`)
- [x] Updates with separate Mudos and system update entries (`updates.webp`)
- [x] Files from phone or computer with QR code, sample address and six-character pairing code (`files.webp`)
- [x] BC-250 hardware tuning (`bc250.webp`)
- [x] Recovery (`recovery.webp`)

## Replace or add during physical UAT

- [ ] USB Stick Creator on a Linux desktop — capture build selection, optional Pre-Seed Keys & Setup Info and Target USB Drive selection without real credentials. Replace the screenshot placeholder in `getting-started/install.md` with the 1080p capture.
- [ ] Live installer — use a spare drive to capture Choose Installation Drive and the erase confirmation. Replace the installer placeholder in `getting-started/install.md`.
- [ ] PC dual-boot — after the new flow is live, capture its drive and install choice screens, verify its precise requirements, and replace the coming-soon section in `getting-started/install.md` and related requirements/FAQ text.
- [ ] Blades Home on a real TV — compare the offscreen metal shader and lighting to the hardware result; replace `home-blades.webp` if the live appearance materially differs.
- [ ] Live controller/Guide with a running game, including Eden's multiplayer controller popup — verify the player assignment and popup close/resume flow, and replace or extend `guide.webp` / `controls.webp` if the real session differs.
- [ ] Live BC-250 tuning result — capture actual sensor readings after guided tuning and the reset-to-stock entry on a cooled board. Replace `bc250.webp` if necessary.
- [ ] On-disk recovery menu and restore flow — capture the physical recovery screen with the factory-restore option, preferably without a network address visible. Replace `recovery.webp` if the live environment differs.

The temporary fake daemon and preview build are outside the repository. Commit only curated screenshots and the guide.
