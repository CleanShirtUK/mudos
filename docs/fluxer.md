# Fluxer social integration (F24)

Implemented on `dev` in `ad4c496` (2026-12-18) against the hosted Fluxer service. Fluxer permits
third-party clients and documents a desktop device handoff, user-session HTTP
API, and WebSocket Gateway. Mudos uses that handoff so a console can be signed
in from another device without an application registration or client secret.

## What Mudos supports

- Accounts and Friends offer Fluxer when the `python-websockets` runtime is
  present. The Dev update installs that dependency through `install.sh`.
- The console requests a five-minute code from `/v1/auth/handoff/initiate`
  and displays a QR code for `https://fluxer.com/login?handoff=1&code=<code>`
  (alongside the manual URL `fluxer.com/login?handoff=1` and approval code).
  Scanning the QR code opens Fluxer with the code pre-filled so the player
  can approve the console directly without typing.
  The daemon polls `/v1/auth/handoff/{code}/status` using its private polling
  secret. Cancel and expiry return to the signed-out state. If approval wins
  the race with cancellation, Mudos revokes that newly issued session.
- The user session is saved with mode 0600 under Mudos's provider configuration.
  The shell receives only the display code and account state. Sign out revokes
  the device session and removes its saved credential and local social markers.
- Gateway version 1 provides the initial relationships, visible presence and
  direct-message channels. It keeps the connection alive with heartbeats and
  resumes or reconnects after an interruption. Friends are mapped into the
  existing social model; text-message history and sending use the HTTP message
  endpoints. Live friend DMs feed the existing unread counts and notices.
- The integration initially targets `fluxer.com`. The API has documented
  discovery for self-hosted installations, which would need an instance picker
  and distinct per-instance accounts. Guild chat, voice and group DMs are out
  of F24's existing per-friend UI scope. The documented presence object exposes
  status and custom status, with no game activity field; Mudos uses online,
  away and offline presence and leaves the player's custom status alone.

OAuth application access is insufficient for the same experience: it grants
identity, email, guild and connection scopes, but the relationship endpoint
requires a user session, and the bot account is separate from the player.
Fluxer's explicitly supported code handoff avoids those application keys.

## Verification and console UAT

The public instance discovery returned the hosted API and Gateway URLs.
Credential-free live tests initiated a handoff, polled its pending status
and cancelled it, and received Gateway Hello (protocol 1, heartbeat 41,250 ms)
using the actual WebSocket library. Unit tests cover approved and denied
handoffs, secret storage, cancellation racing approval, revocation, Gateway
Identify and Resume, presence, friend-only messages and history. The shell
was reconfigured and built with the new QML page.

On the console after the Dev update, approve a sign-in from **System › Accounts
› Fluxer** using a real Fluxer account. With a second friend account, check
online/away/offline changes, send and receive messages, chat history, unread
and Guide notifications while playing, and reconnect after interrupting the
network. Sign out and verify that the console disappears from the account's
linked devices and that other devices stay signed in. Test cancellation and
expiry with an unused code. These authenticated checks require real accounts.

## API references

- [Third-party clients](https://fluxer.com/help/third-party-clients) and
  [sign-in help](https://fluxer.com/help/sign-in-problems)
- [Authentication and desktop handoff](https://docs.fluxer.com/http-api/authentication/)
  and [OAuth2 scopes](https://docs.fluxer.com/http-api/oauth2/)
- [Instance discovery](https://docs.fluxer.com/http-api/instance/),
  [Gateway overview](https://docs.fluxer.com/gateway/overview/) and
  [Gateway events](https://docs.fluxer.com/gateway/events/)
- [Relationships](https://docs.fluxer.com/http-api/users/relationships/),
  [private channels](https://docs.fluxer.com/http-api/users/private-channels/)
  and [messages](https://docs.fluxer.com/http-api/messages/)
