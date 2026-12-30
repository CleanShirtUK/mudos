# Privacy Policy

Mudos is an open-source console operating system and desktop companion app that runs **locally on your own hardware**. The Mudos project does not operate a central user-data server, does not sell or share personal data, and does not collect telemetry or analytics.

## Google Drive (Saves)

If you choose to connect **Google Drive** under **System › Accounts and saves › Saves**:

- **Scope requested:** `https://www.googleapis.com/auth/drive.file` only. Mudos can only create, read and update files and folders that it creates itself (inside a `mudos-saves` folder in your Google Drive). It cannot see or access any other files in your Drive.
- **How data is used:** Save games and emulator profiles are copied between your console and your own Google Drive directly using `rclone` and `Ludusavi`.
- **Where tokens are stored:** Your Google OAuth refresh token is stored locally on your console in `~/.config/mudos/home-saves/` (mode `0600`) and is never sent to the Mudos developers or any third-party relay.
- **Revoking access:** Disconnect at any time under **System › Accounts and saves › Saves**, or revoke Mudos from your [Google Account third-party access settings](https://myaccount.google.com/permissions).

## Other connected services

When you connect optional game stores, ROM managers, social apps, metadata providers or mod catalogues — including Steam, Epic Games, GOG, EA, Ubisoft, Battle.net, Xbox, RomM, Discord, Fluxer, IGDB, SteamGridDB, GameBanana, Thunderstore and Fusion Fix — your console communicates directly with those services. Their own privacy policies govern how they handle your account and data.

## Local files, USB seeds & logs

- If you use Mudos Desktop's USB Stick Creator to pre-seed accounts, store sign-ins are encrypted on the stick (`mudos-accounts.enc`) using your six-digit PIN (scrypt + AES-256-GCM). See [How does the USB seed protect my accounts?](recovery/faq.md#how-does-the-usb-seed-protect-my-accounts).
- Bug-report logs are generated only when you press **Save logs**. Always review logs and remove personal details before sharing them publicly.

## Contact

Questions or privacy concerns can be raised on [GitHub](https://github.com/CleanShirtUK/mudos/issues) or in the [Mudos Discord](https://discord.gg/AspNDfq5Ku).
