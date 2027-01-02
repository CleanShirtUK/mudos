# OpenBNet offline prototype

> **v1 status (2 January 2027):** Battle.net (`BattleNetProvider`) remains the
> default route. OpenBNet stays an opt-in read-only preview (`openbnet.enabled`)
> pending selection of a reviewed open-source Ribbit/TACT/CASC upstream and
> publisher-safe test-account verification.

Keep `battlenet` as the default. Start by comparing catalogue and build metadata in a separate namespace. Replacing the client requires an authorised way to check ownership, deliver content and start each game.

## Exercise the prototype

Use a disposable Mudos data directory with synthetic data. Only the JSON boolean `true` for the database setting `openbnet.enabled` adds the provider at daemon startup. The default is false. For a test context, call `ctx.db.set_setting("openbnet.enabled", True)` before `build_providers(ctx)`. Set it to false and rebuild providers to disable. Use a disposable library because disabling registration leaves previously imported database rows behind.

Place this UTF-8 snapshot in `ctx.paths.data / "openbnet" / "catalogue.json"` and refresh the provider.

```json
{
  "games": [
    {"product": "demo", "title": "Sample game", "download_size": 2048},
    {"product": "demo2", "title": "Second game", "install": {"build": "1.2", "size": 4096}}
  ]
}
```

The fixture models one Windows build per product. Product codes use 1–64 ASCII letters, digits, underscores or hyphens and start with a letter or digit. Keys are trimmed and lowercased. Sizes are nonnegative integer bytes. An optional install record requires both a build string and size. Its displayed path derives from the OpenBNet install root and product key. The provider trusts no supplied paths and inspects no game files.

Availability checks for a regular file. Refresh rejects malformed games, duplicate keys and snapshots over 256 KiB as a whole, preserving the previous library on failure. An empty games list clears the catalogue. The provider reports no credentials, account or updates. All entries are read-only. The JSON format is local to Mudos. The tests fake shared services and run without a store transport.

## What a native client would need

This assessment uses the checkout's [Battle.net provider](../daemon/mudosd/providers/battlenet.py), [Agent metadata reader](../daemon/mudosd/providers/battlenet_agent.py) and [backlog](backlog.md) (B32, B40, F10). Treat protocol support, third-party licences and service permissions as open questions pending review.

| Area | Existing path and native work |
| --- | --- |
| Account and catalogue | Mudos reads account-site data and separately checks the Windows client's runtime session. A native helper needs approved access to account-specific products, status, region, editions, subscriptions and expiry. Distinguish an offline or stale answer from a confirmed empty library. |
| Ribbit and TACT | Evaluate Ribbit for regional build and CDN discovery. Map product, branch, locale and platform to a pinned build, then resolve TACT configuration, encoding tables, manifests and downloadable objects. Public build visibility alone says nothing about ownership. |
| CASC and installation | Evaluate a compatible CASC reader against synthetic indexes and content archives. A writer must validate manifests, sizes, integrity and target paths, support space checks, cancellation and resume, then commit files and install records together. Compare with Agent's local product records. Keep the official client's directories under its control. |
| Updates and removal | Compare installed and advertised builds on the same branch. Stage changed chunks, verify, recover from interruption, roll back on failure and report progress through Downloads. Prove repair and uninstall preserve saves and shared files. |
| Launch | Today the signed client drives Agent installs and handles launch IPC under Wine. A native downloader still needs a supported per-title launch session, runtime dependencies, region, arguments and exit tracking. Test Proton, DRM and anti-cheat compatibility per build. Retain the signed client where required. |

Treat openbnet as a candidate until a specific upstream and revision are identified. Record its licence, dependency licences, linking and distribution obligations, supported products, maintenance and Linux architecture coverage. Review publisher terms and permissions for automation, API use, CDN access and redistribution separately. Ship only reviewed components. The backlog records Agent rejecting unsigned install requests. Use supported interfaces or hand off to the signed client.

## Identity and linked stores

Require a registered application and documented scopes. Confirm which Battle.net OAuth grants support an installed client. Use a system browser, an exact registered redirect, single-use state and authorization code with PKCE where supported. Keep any confidential exchange on an approved backend. Leave 2FA, device approvals and recovery in the publisher UI. Handle denial, timeout, expiry, revocation and account changes. Store any permitted session in the OS keyring, isolate caches by account and region, and clear them on sign-out. Treat API identity, entitlement access and a game's runtime session as separate approvals.

Keep Steam purchases and Steam launch ownership with Steam. Distinguish Steam sign-in from account linking. For Xbox Game Pass, confirm the linked publisher identity, active subscription and current title entitlement independently. Preserve Mudos's existing publisher mappings and avoid merging games by name. Require explicit consent for link changes and explain relink restrictions first. A cached install proves neither ownership nor a link.

## Before any real-account test

1. Pin and audit the candidate and dependencies. Obtain rights and service approvals for the specific operations, endpoints and test title. Record the permitted scopes and stop if a required interface is unavailable.
2. Register a dedicated test application and redirect. Implement a separately gated, read-only adapter. Review session isolation, callback validation, redaction, revocation and cleanup. Keep install, linking and launch disabled.
3. With outbound traffic blocked, use fake servers to exercise successful and cancelled consent, 2FA challenges, invalid callbacks, expiry, rate limits, account switches, linked and unlinked subscriptions, corrupt manifests and interrupted writes. Verify rollback and run the existing Battle.net regression suite with fakes.
4. Obtain explicit approval from the test account owner and project maintainer for a bounded read-only trial. Prepare an isolated profile, empty keyring and database, approved test account, endpoint allowlist and redacted diagnostics. Verify disabling the experiment and discarding its state restores the default setup.
5. Start with identity only, then compare one approved entitlement against the official UI. Stop on unexpected permissions, challenges or account mismatch. Revoke access and discard trial data. Require separate approval and per-title evidence before downloads, link changes or launch.
