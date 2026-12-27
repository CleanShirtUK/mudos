import datetime as dt
import time
import unittest
from types import SimpleNamespace
from unittest import mock

from mudosd.network import NetworkService
from mudosd.store import (
    EPIC_POST_ROLLOVER_RETRIES,
    Store,
    _epic_next_boundary,
    _fmt_utc,
    _is_expired,
    _parse_utc,
    _prune_expired_epic,
    offer,
)


def _epic_element(title: str, slug: str, *, cur=None, up=None, price=1999):
    return {
        "title": title,
        "productSlug": slug,
        "offerType": "BASE_GAME",
        "price": {"totalPrice": {"currencyCode": "GBP", "originalPrice": price}},
        "keyImages": [{"type": "OfferImageWide", "url": f"https://cdn.example/{slug}.jpg"}],
        "promotions": {
            "promotionalOffers": [{"promotionalOffers": cur}] if cur else [],
            "upcomingPromotionalOffers": [{"promotionalOffers": up}] if up else [],
        },
    }


def _promo(start: dt.datetime, end: dt.datetime, pct: int = 0) -> dict:
    return {
        "startDate": start.isoformat().replace("+00:00", "Z"),
        "endDate": end.isoformat().replace("+00:00", "Z"),
        "discountSetting": {"discountPercentage": pct},
    }


class EpicFreeTests(unittest.IsolatedAsyncioTestCase):
    def _make_store(self):
        db = SimpleNamespace(
            setting=lambda k, d=None: "GB" if k == "storeCountry" else d,
            games=list,
        )
        notified = []
        rpc = SimpleNamespace(notify=lambda m, p: notified.append((m, p)))
        st = Store(SimpleNamespace(db=db, rpc=rpc, metadata=SimpleNamespace(keys=SimpleNamespace(load=dict))))
        return st, notified

    def test_parse_utc_and_expiry_boundary(self):
        now = dt.datetime(2026, 12, 27, 16, 0, 0, tzinfo=dt.UTC)
        self.assertEqual(_parse_utc("2026-12-27T16:00:00Z"), now)
        self.assertEqual(_parse_utc("2026-12-27T16:00:00+00:00"), now)
        self.assertEqual(_parse_utc("2026-12-27"), dt.datetime(2026, 12, 27, 0, 0, 0, tzinfo=dt.UTC))
        self.assertIsNone(_parse_utc("not-a-date"))
        self.assertIsNone(_parse_utc(""))
        self.assertTrue(_is_expired("2026-12-27T16:00:00Z", now))
        self.assertTrue(_is_expired("2026-12-27T15:59:59Z", now))
        self.assertFalse(_is_expired("2026-12-27T16:00:01Z", now))
        self.assertFalse(_is_expired("", now))

    async def test_epic_free_strict_discount_and_exact_utc_windows(self):
        st, _ = self._make_store()
        now = dt.datetime(2026, 12, 27, 12, 0, 0, tzinfo=dt.UTC)
        later = now + dt.timedelta(hours=4)
        tomorrow = later + dt.timedelta(days=1)

        els = [
            _epic_element(
                "Active Free",
                "active-free",
                cur=[
                    _promo(now - dt.timedelta(hours=20), later, pct=0),
                    _promo(now - dt.timedelta(hours=1), tomorrow, pct=50),
                ],
            ),
            _epic_element(
                "Boundary Expired",
                "boundary-expired",
                cur=[_promo(now - dt.timedelta(days=1), now, pct=0)],
            ),
            _epic_element(
                "Discount Only",
                "discount-only",
                cur=[_promo(now - dt.timedelta(hours=1), later, pct=75)],
            ),
            _epic_element(
                "Upcoming Free",
                "upcoming-free",
                up=[
                    _promo(later, tomorrow, pct=0),
                    _promo(now + dt.timedelta(minutes=30), later, pct=25),
                ],
            ),
        ]
        st._get = mock.AsyncMock(return_value={"data": {"Catalog": {"searchStore": {"elements": els}}}})

        fake_dt = mock.Mock(wraps=dt.datetime)
        fake_dt.now.return_value = now
        with mock.patch("mudosd.store.dt.datetime", fake_dt):
            now_list, soon_list = await st._epic_free()

        self.assertEqual([x["title"] for x in now_list], ["Active Free"])
        self.assertEqual(now_list[0]["offers"][0]["until"], _fmt_utc(later))
        self.assertTrue(now_list[0]["offers"][0]["freeToKeep"])

        self.assertEqual([x["title"] for x in soon_list], ["Upcoming Free"])
        self.assertEqual(soon_list[0]["freeFrom"], _fmt_utc(later))

    async def test_cache_caps_at_promo_boundary_and_force_bypasses(self):
        st, _ = self._make_store()
        base = 1_800_000_000.0
        soon_end = dt.datetime.fromtimestamp(base + 120, tz=dt.UTC)
        next_end = dt.datetime.fromtimestamp(base + 3600, tz=dt.UTC)

        first_item = {"key": "game-a", "title": "Game A", "offers": [
            offer("epic", "game-a", "https://store.epicgames.com/en-GB/p/game-a",
                  cents=0, original=1999, currency="GBP", until=_fmt_utc(soon_end), free_now=True)
        ], "art": {}}
        second_item = {"key": "game-b", "title": "Game B", "offers": [
            offer("epic", "game-b", "https://store.epicgames.com/en-GB/p/game-b",
                  cents=0, original=2999, currency="GBP", until=_fmt_utc(next_end), free_now=True)
        ], "art": {}}

        st._ports = mock.AsyncMock(return_value=[])
        st._steam_featured = mock.AsyncMock(return_value={})
        st._gog = mock.AsyncMock(return_value=[])
        st._epic_free = mock.AsyncMock(side_effect=[([first_item], []), ([second_item], [])])

        with mock.patch("mudosd.store.time.time", return_value=base):
            r1 = await st.rpc_home()
        free1 = next(s for s in r1["sections"] if s["id"] == "free")["items"]
        self.assertEqual([x["title"] for x in free1], ["Game A"])
        self.assertEqual(st._epic_free.await_count, 1)

        # Within 30 min TTL, but before promo boundary: cache hit.
        with mock.patch("mudosd.store.time.time", return_value=base + 60):
            r2 = await st.rpc_home()
        self.assertEqual(st._epic_free.await_count, 1)
        self.assertEqual(next(s for s in r2["sections"] if s["id"] == "free")["items"][0]["title"], "Game A")

        # Past promo boundary (still well within 30 min): re-fetches immediately.
        with mock.patch("mudosd.store.time.time", return_value=base + 121):
            r3 = await st.rpc_home()
        self.assertEqual(st._epic_free.await_count, 2)
        self.assertEqual(next(s for s in r3["sections"] if s["id"] == "free")["items"][0]["title"], "Game B")

        # force=True bypasses valid cache.
        st._epic_free.side_effect = [([second_item], [])]
        with mock.patch("mudosd.store.time.time", return_value=base + 130):
            await st.rpc_home(force=True)
        self.assertEqual(st._epic_free.await_count, 3)

    def test_prune_expired_and_next_boundary(self):
        now_dt = dt.datetime(2026, 12, 27, 16, 0, 0, tzinfo=dt.UTC)
        now_ep = now_dt.timestamp()
        expired = {"key": "old", "offers": [{"freeToKeep": True, "until": "2026-12-27T16:00:00Z"}]}
        live = {"key": "new", "offers": [{"freeToKeep": True, "until": "2026-12-28T16:00:00Z"}]}
        soon = {"key": "next", "freeFrom": "2026-12-27T18:00:00Z"}

        self.assertEqual(_prune_expired_epic([expired, live], now_dt), [live])
        self.assertEqual(
            _epic_next_boundary([expired, live], [soon], now=now_ep),
            dt.datetime(2026, 12, 27, 18, 0, 0, tzinfo=dt.UTC).timestamp(),
        )

    async def test_rpc_game_drops_expired_incoming_and_invalidates_expired_cache(self):
        st, _ = self._make_store()
        st._steam_search = mock.AsyncMock(return_value=[])
        st._gog = mock.AsyncMock(return_value=[])
        st._steam_details = mock.AsyncMock(return_value={})
        st._gog_details = mock.AsyncMock(return_value={})
        st._epic_link = mock.AsyncMock(return_value=None)

        expired_offer = offer(
            "epic", "deathloop", "https://store.epicgames.com/en-GB/p/deathloop",
            cents=0, original=4999, currency="GBP", until="2020-01-01T16:00:00Z", free_now=True,
        )
        res = await st.rpc_game("Deathloop", offers=[expired_offer])
        self.assertEqual(res["offers"], [])

        # Seed cache with an expired freeToKeep offer; rpc_game must force refresh.
        future_offer = offer(
            "epic", "deathloop", "https://store.epicgames.com/en-GB/p/deathloop",
            cents=0, original=4999, currency="GBP", until="2099-01-01T16:00:00Z", free_now=True,
        )
        st._cache["game:GB:deathloop"] = (
            time.time() + 900,
            {"offers": [expired_offer], "art": {}},
        )
        res2 = await st.rpc_game("Deathloop", offers=[future_offer])
        self.assertEqual(len(res2["offers"]), 1)
        self.assertEqual(res2["offers"][0]["until"], "2099-01-01T16:00:00Z")

    async def test_refresh_epic_notifies_on_change_and_retries_after_rollover_lag(self):
        st, notified = self._make_store()
        base = 1_800_000_000.0
        end1 = _fmt_utc(dt.datetime.fromtimestamp(base + 100, tz=dt.UTC))
        end2 = _fmt_utc(dt.datetime.fromtimestamp(base + 3600, tz=dt.UTC))
        item1 = {"key": "g1", "title": "G1", "offers": [
            offer("epic", "g1", "https://store.epicgames.com/en-GB/p/g1",
                  cents=0, original=1000, currency="GBP", until=end1, free_now=True)
        ], "art": {}}
        item2 = {"key": "g2", "title": "G2", "offers": [
            offer("epic", "g2", "https://store.epicgames.com/en-GB/p/g2",
                  cents=0, original=1000, currency="GBP", until=end2, free_now=True)
        ], "art": {}}

        st._epic_free = mock.AsyncMock(return_value=([item1], []))
        with mock.patch("mudosd.store.time.time", return_value=base):
            changed = await st._refresh_epic(force=True)
        self.assertFalse(changed)
        self.assertEqual(notified, [])

        # Rollover elapsed, but CDN still returns item1: no notification, retry scheduled.
        with mock.patch("mudosd.store.time.time", return_value=base + 105):
            changed = await st._refresh_epic(force=True)
        self.assertFalse(changed)
        self.assertEqual(notified, [])
        self.assertEqual(st._epic_next_check, base + 105 + EPIC_POST_ROLLOVER_RETRIES[0])

        # CDN now serves item2: emits store.changed and resets retry index.
        st._epic_free = mock.AsyncMock(return_value=([item2], []))
        with mock.patch("mudosd.store.time.time", return_value=base + 230):
            changed = await st._refresh_epic(force=True)
        self.assertTrue(changed)
        self.assertEqual(notified, [("store.changed", {"reason": "epic", "country": "GB"})])
        self.assertEqual(st._epic_retry_idx, 0)

    def test_network_announce_wakes_store_only_on_offline_to_online(self):
        store = SimpleNamespace(on_network_online=mock.Mock())
        rpc = SimpleNamespace(notify=mock.Mock())
        svc = NetworkService.__new__(NetworkService)
        svc.ctx = SimpleNamespace(rpc=rpc, store=store)
        svc._last = None

        svc._announce({"online": False, "state": "disconnected"})
        store.on_network_online.assert_not_called()

        svc._announce({"online": True, "state": "wifi", "signal": 60})
        store.on_network_online.assert_called_once()

        # Signal strength change while staying online should not re-wake store.
        svc._announce({"online": True, "state": "wifi", "signal": 70})
        store.on_network_online.assert_called_once()

        # Offline then online again wakes store again.
        svc._announce({"online": False, "state": "disconnected"})
        svc._announce({"online": True, "state": "wifi", "signal": 80})
        self.assertEqual(store.on_network_online.call_count, 2)


if __name__ == "__main__":
    unittest.main()
