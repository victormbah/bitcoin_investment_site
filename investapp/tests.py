import time
from io import StringIO
from decimal import Decimal
from unittest.mock import Mock, patch

import requests
from django.contrib.auth.models import User
from django.core.cache import cache
from django.core.management import call_command
from django.test import Client, SimpleTestCase, TestCase
from django.urls import reverse

from . import bots, prices, throttle
from .models import STARTING_CASH, Account, Trade

PRICE = Decimal("50000.00")
QUOTE = {"price": PRICE, "change": 1.5, "fresh": True}


class SiteTestCase(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("sam", password="correct-horse-9")
        self.client.force_login(self.user)
        self.set_quote(QUOTE)

        self.stop_bots()

    def stop_bots(self):
        patcher = patch("investapp.views.take_turn")
        patcher.start()
        self.addCleanup(patcher.stop)

    def set_quote(self, quote):
        patcher = patch("investapp.views.get_quote", return_value=quote)
        patcher.start()
        self.addCleanup(patcher.stop)

    def trade(self, **data):
        return self.client.post(reverse("trade"), data, follow=True)

    @property
    def account(self):
        return Account.for_user(self.user)


class TradingTests(SiteTestCase):
    def test_buy_moves_cash_into_btc(self):
        self.trade(side="buy", amount="1000")
        self.assertEqual(self.account.cash, Decimal("9000.00"))
        self.assertEqual(self.account.btc, Decimal("0.02"))
        self.assertEqual(self.account.average_buy_price, PRICE)

    def test_profit_follows_the_market(self):
        self.trade(side="buy", amount="1000")
        self.assertEqual(self.account.total_value(Decimal("60000")), Decimal("10200.00"))
        self.assertEqual(self.account.total_value(Decimal("40000")), Decimal("9800.00"))

    def test_partial_sell_keeps_average_price(self):
        self.trade(side="buy", amount="1000")
        self.trade(side="sell", amount="250")
        self.assertEqual(self.account.cash, Decimal("9250.00"))
        self.assertEqual(self.account.btc, Decimal("0.015"))
        self.assertEqual(self.account.average_buy_price, PRICE)

    def test_max_buy_then_max_sell_leaves_nothing_behind(self):
        self.trade(side="buy", everything="1")
        self.assertEqual(self.account.cash, 0)
        self.trade(side="sell", everything="1")
        self.assertEqual((self.account.btc, self.account.cost_basis), (0, 0))
        self.assertEqual(self.account.cash, STARTING_CASH)

    def test_rounding_never_shows_an_instant_loss(self):
        price = Decimal("50843.00")
        for amount in ("2500", "4000", "1", "33.33"):
            with self.subTest(amount):
                Account.reset(self.user)
                Account.trade(self.user, "buy", price, Decimal(amount))
                self.assertEqual(self.account.total_value(price), STARTING_CASH)
                Account.trade(self.user, "sell", price, Decimal(amount))
                self.assertEqual(self.account.cash, STARTING_CASH)
                self.assertGreaterEqual(self.account.btc, 0)

    def test_bad_trades_change_nothing(self):
        for data in (
            {"side": "buy", "amount": "10000.01"},
            {"side": "buy", "amount": "-5"},
            {"side": "buy", "amount": "0.5"},
            {"side": "buy", "amount": "abc"},
            {"side": "buy", "amount": "NaN"},
            {"side": "buy"},
            {"side": "hold", "amount": "5"},
            {"side": "sell", "amount": "5"},
            {"side": "sell", "everything": "1"},
        ):
            with self.subTest(data):
                self.assertContains(self.trade(**data), "notice error")
                self.assertEqual(self.account.cash, STARTING_CASH)
        self.assertFalse(Trade.objects.exists())

    def test_cannot_sell_more_than_held(self):
        self.trade(side="buy", amount="100")
        self.assertContains(self.trade(side="sell", amount="101"), "Enter that much or less")
        self.assertEqual(self.account.cash, Decimal("9900.00"))

    def test_no_trading_without_a_fresh_price(self):
        for quote in (None, {**QUOTE, "fresh": False}):
            self.set_quote(quote)
            self.assertContains(self.trade(side="buy", amount="100"), "trading is paused")
        self.assertFalse(Trade.objects.exists())

    def test_reset_only_affects_own_portfolio(self):
        other = User.objects.create_user("alex")
        Account.trade(other, "buy", PRICE, Decimal("100"))
        self.trade(side="buy", amount="100")
        self.client.post(reverse("reset"))
        self.assertEqual(self.account.cash, STARTING_CASH)
        self.assertEqual(list(Trade.objects.values_list("user", flat=True)), [other.id])

    def test_state_changes_need_post_and_csrf(self):
        strict = Client(enforce_csrf_checks=True)
        strict.force_login(self.user)
        for name in ("trade", "reset"):
            self.assertEqual(self.client.get(reverse(name)).status_code, 405)
            self.assertEqual(strict.post(reverse(name)).status_code, 403)


class PageTests(SiteTestCase):
    def test_home_explains_there_are_no_deposits_or_withdrawals(self):
        response = self.client.get(reverse("home"))
        self.assertContains(response, "nothing to pay in or cash out")
        self.assertContains(response, "data-whatif")

    def test_every_page_has_the_demo_notice_and_tag(self):
        for name in ("dashboard", "leaderboard", "home"):
            response = self.client.get(reverse(name))
            self.assertContains(response, "balances are play money")
            self.assertContains(response, 'class="tag">Demo<')
        self.client.logout()
        for name in ("home", "login", "signup"):
            response = self.client.get(reverse(name))
            self.assertContains(response, "balances are play money")
            self.assertContains(response, 'class="tag">Demo<')

    def test_buy_page_only_points_to_the_regulator(self):
        self.client.logout()
        response = self.client.get(reverse("buy_bitcoin"))
        self.assertContains(response, 'href="https://sec.gov.ng/')
        self.assertContains(response, "We aren't paid by these companies")
        self.assertNotContains(response, "<input")
        self.assertNotContains(self.client.get(reverse("home")), "MoonPay")

    def test_pages_survive_missing_price(self):
        self.set_quote(None)
        for name in ("home", "dashboard", "leaderboard"):
            self.assertContains(self.client.get(reverse(name)), "unavailable")

    def test_private_pages_need_login(self):
        self.client.logout()
        for name in ("dashboard", "leaderboard"):
            url = reverse(name)
            self.assertRedirects(self.client.get(url), f"{reverse('login')}?next={url}")

    def test_signup_checks_password_and_creates_account(self):
        self.client.logout()
        url = reverse("signup")
        self.client.post(url, {"username": "new", "password1": "12345", "password2": "12345"})
        self.assertFalse(User.objects.filter(username="new").exists())
        response = self.client.post(
            url, {"username": "new", "password1": "correct-horse-9", "password2": "correct-horse-9"}
        )
        self.assertRedirects(response, reverse("recovery_code"))
        self.assertEqual(Account.objects.get(user__username="new").cash, STARTING_CASH)

    def test_login_and_logout(self):
        self.client.logout()
        response = self.client.post(reverse("login"), {"username": "sam", "password": "correct-horse-9"})
        self.assertRedirects(response, reverse("dashboard"))
        self.assertRedirects(self.client.post(reverse("logout")), reverse("home"))

    def test_leaderboard_ranks_traders_once_by_value(self):
        winner = User.objects.create_user("winner")
        User.objects.create_user("idle")
        Account.trade(winner, "buy", Decimal("25000"), Decimal("500"))
        Account.trade(winner, "buy", Decimal("25000"), Decimal("500"))
        self.trade(side="buy", amount="100")
        rows = self.client.get(reverse("leaderboard")).context["rows"]
        self.assertEqual([r["name"] for r in rows], ["winner", "sam"])
        self.assertEqual(rows[0]["pct"], 10)

    def test_history_rejects_unknown_ranges(self):
        self.assertEqual(self.client.get(reverse("api_history"), {"days": "9999"}).status_code, 400)


class AccountAccessTests(SiteTestCase):
    def setUp(self):
        super().setUp()
        cache.clear()
        self.addCleanup(cache.clear)
        self.code = self.account.new_recovery_code()
        self.client.logout()

    def recover(self, username="sam", code=None, password="brand-new-horse-7"):
        return self.client.post(reverse("recover"), {
            "username": username, "code": code or self.code,
            "new_password1": password, "new_password2": password,
        })

    def can_log_in(self, password):
        return Client().login(username="sam", password=password)

    def test_code_sets_a_new_password_once(self):
        other_device = Client()
        other_device.login(username="sam", password="correct-horse-9")
        self.assertRedirects(self.recover(code=self.code.lower().replace("-", " ")), reverse("recovery_code"))
        self.assertTrue(self.can_log_in("brand-new-horse-7"))
        self.assertFalse(self.can_log_in("correct-horse-9"))
        self.assertEqual(other_device.get(reverse("dashboard")).status_code, 302)  # signed out
        self.client.logout()
        self.assertContains(self.recover(password="another-horse-8"), "don&#x27;t match")

    def test_wrong_code_weak_password_staff_and_bots_are_refused(self):
        self.assertContains(self.recover(code="AAAA-AAAA-AAAA-AAAA-AAAA"), "don&#x27;t match")
        self.assertContains(self.recover(username="nobody"), "don&#x27;t match")
        self.assertContains(self.recover(password="123"), "too short")
        for change in ({"is_staff": True}, {"is_staff": False, "is_active": False}):
            User.objects.filter(pk=self.user.pk).update(**change)
            self.assertContains(self.recover(), "don&#x27;t match")

    def test_account_without_a_code_cannot_be_recovered(self):
        Account.objects.update(recovery_hash="")
        self.assertContains(self.recover(), "don&#x27;t match")

    def test_recovery_and_login_pause_after_too_many_tries(self):
        for _ in range(throttle.MAX_FAILURES):
            throttle.record_failure("recovery", "sam")
            self.assertFalse(self.can_log_in("wrong"))
        self.assertContains(self.recover(), "Too many wrong tries")
        self.assertFalse(self.can_log_in("correct-horse-9"))
        cache.clear()
        self.assertTrue(self.can_log_in("correct-horse-9"))

    def test_code_is_shown_until_saved_and_a_new_one_needs_the_password(self):
        self.client.login(username="sam", password="correct-horse-9")
        url = reverse("recovery_code")
        self.assertContains(self.client.post(url, {"password": "wrong"}), "isn&#x27;t right")
        self.client.post(url, {"password": "correct-horse-9"})
        self.assertContains(self.client.get(url), 'class="code"')
        self.client.post(url, {"saved": "1"})
        self.assertNotContains(self.client.get(url), 'class="code"')
        self.assertFalse(self.account.check_recovery_code(self.code))


class EnsureAdminTests(TestCase):
    def run_with(self, **env):
        out = StringIO()
        with patch.dict("os.environ", env):
            call_command("ensure_admin", stdout=out, stderr=out)
        return out.getvalue()

    def test_creates_an_admin_who_can_sign_in(self):
        self.run_with(ADMIN_USERNAME="boss", ADMIN_PASSWORD="correct-horse-9")
        self.assertTrue(self.client.login(username="boss", password="correct-horse-9"))
        for page in ("", "auth/user/", "investapp/account/", "investapp/trade/"):
            self.assertEqual(self.client.get(f"/admin/{page}").status_code, 200)

    def test_migrate_creates_the_admin(self):
        with patch.dict("os.environ", ADMIN_USERNAME="boss", ADMIN_PASSWORD="correct-horse-9"):
            call_command("migrate", verbosity=0)
        self.assertTrue(User.objects.get(username="boss").is_superuser)

    def test_never_changes_existing_users_or_accepts_weak_passwords(self):
        User.objects.create_user("sam", password="correct-horse-9")
        self.assertIn("already has", self.run_with(ADMIN_USERNAME="Sam", ADMIN_PASSWORD="another-horse-8"))
        self.assertIn("not created", self.run_with(ADMIN_USERNAME="boss", ADMIN_PASSWORD="123"))
        self.run_with(ADMIN_USERNAME="", ADMIN_PASSWORD="")
        self.assertFalse(User.objects.filter(is_superuser=True).exists())
        self.assertTrue(self.client.login(username="sam", password="correct-horse-9"))


class LiveBoardTests(SiteTestCase):
    def setUp(self):
        super().setUp()
        cache.clear()
        self.addCleanup(cache.clear)

    def test_bots_are_always_labelled_and_people_never_are(self):
        with patch("investapp.bots.random.choice", return_value="Steady Bot"):
            bots.take_turn(QUOTE)
        self.trade(side="buy", amount="100")
        for name in ("leaderboard", "leaderboard_live"):
            html = self.client.get(reverse(name)).content.decode()
            board = html[html.index('class="ranks"'):html.index("</ul>")]
            self.assertEqual(board.count('class="tag">Bot<'), 2)  # one in the ranking, one in the feed
            self.assertInHTML('<strong>Steady Bot</strong>', html)

    def test_every_strategy_trades_within_its_means(self):
        for name in bots.BOTS:
            for change in (2, -2):
                with self.subTest(name=name, change=change):
                    cache.clear()
                    side = random_choice_for(name)
                    with patch("investapp.bots.random.choice", side_effect=side):
                        bots.take_turn({**QUOTE, "change": change})
                    account = Account.objects.get(user__username=name)
                    self.assertTrue(account.is_bot)
                    self.assertFalse(account.user.has_usable_password())
                    self.assertGreaterEqual(min(account.cash, account.btc), 0)
        self.assertEqual(Trade.objects.count(), 2 * len(bots.BOTS))

    def test_bots_wait_between_turns_and_need_a_fresh_price(self):
        bots.take_turn(None)
        bots.take_turn({**QUOTE, "fresh": False})
        self.assertFalse(Trade.objects.exists())
        bots.take_turn(QUOTE)
        bots.take_turn(QUOTE)
        self.assertEqual(Trade.objects.count(), 1)

    def test_players_cannot_take_a_bot_name(self):
        self.client.logout()
        self.client.post(reverse("signup"), {
            "username": "Trend Bot", "password1": "correct-horse-9", "password2": "correct-horse-9",
        })
        self.assertFalse(User.objects.filter(username="Trend Bot").exists())

    def test_live_board_needs_login(self):
        self.client.logout()
        self.assertEqual(self.client.get(reverse("leaderboard_live")).status_code, 302)


def random_choice_for(name):
    """Pick this bot; let Coin Flip Bot choose to sell."""
    return lambda options: name if name in options else Trade.SELL


class PriceTests(SimpleTestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)

    def reply(self, data):
        return Mock(json=Mock(return_value=data))

    def test_caches_then_falls_back_to_last_price(self):
        good = self.reply({"bitcoin": {"usd": 50000, "usd_24h_change": 2}})
        with patch("investapp.prices.requests.get", return_value=good) as get:
            self.assertEqual(prices.get_quote(), {"price": PRICE, "change": 2.0, "fresh": True})
            prices.get_quote()
            self.assertEqual(get.call_count, 1)
        now = time.time()
        # A short outage keeps trading open; a longer one marks the price as stale.
        for seconds, fresh in ((120, True), (400, False)):
            cache.delete_many(["btc-quote:failed", "source-failed:coingecko", "source-failed:kraken"])
            with (
                patch("investapp.prices.time.time", return_value=now + seconds),
                patch("investapp.prices.requests.get", side_effect=requests.Timeout) as get,
            ):
                self.assertEqual(prices.get_quote(), {"price": PRICE, "change": 2.0, "fresh": fresh})
                self.assertEqual(get.call_count, 2)  # CoinGecko, then Kraken

    def test_failures_are_not_retried_immediately(self):
        with patch("investapp.prices.requests.get", side_effect=requests.Timeout) as get:
            self.assertIsNone(prices.get_quote())
            self.assertIsNone(prices.get_quote())
            self.assertEqual(get.call_count, 2)

    def test_bad_data_is_never_a_price(self):
        for data in ({}, {"bitcoin": {"usd": 0}}, {"bitcoin": {"usd": None}}, []):
            cache.clear()
            with self.subTest(data), patch("investapp.prices.requests.get", return_value=self.reply(data)):
                self.assertIsNone(prices.get_quote())

    def test_history_is_thinned_and_keeps_latest_point(self):
        points = [[i, 100 + i] for i in range(1000)]
        with patch("investapp.prices.requests.get", return_value=self.reply({"prices": points})):
            result = prices.get_history(30)
        self.assertLessEqual(len(result), 250)
        self.assertEqual(result[-1], [999, 1099.0])

    def test_kraken_takes_over_when_coingecko_is_rate_limited(self):
        candles = [[1000 + i, "0", "0", "0", str(50000 + i * 100), "0", "0", 1] for i in range(11)]
        kraken = self.reply({"error": [], "result": {"XXBTZUSD": candles, "last": 1009}})

        def get(url, **kwargs):
            if "coingecko" in url:
                raise requests.HTTPError("429 Too Many Requests")
            return kraken

        with patch("investapp.prices.requests.get", side_effect=get):
            self.assertEqual(
                prices.get_quote(), {"price": Decimal("51000.00"), "change": 2.0, "fresh": True}
            )
            history = prices.get_history(30)
        self.assertEqual((history[0], history[-1]), ([1000000, 50000.0], [1010000, 51000.0]))

    def test_kraken_error_reply_is_not_a_price(self):
        reply = self.reply({"error": ["EGeneral:Too many requests"], "result": {}})
        with patch("investapp.prices.requests.get", return_value=reply):
            self.assertIsNone(prices.get_quote())

    def test_a_failed_source_is_skipped_for_other_requests(self):
        candles = [[1000 + i, "0", "0", "0", "50000", "0", "0", 1] for i in range(5)]
        calls = []

        def get(url, **kwargs):
            calls.append(url)
            if "coingecko" in url:
                raise requests.HTTPError("429 Too Many Requests")
            return self.reply({"error": [], "result": {"XXBTZUSD": candles, "last": 1}})

        with patch("investapp.prices.requests.get", side_effect=get):
            prices.get_quote()
            prices.get_history(7)
            prices.get_history(30)
        self.assertEqual(sum("coingecko" in url for url in calls), 1)

    def test_visitors_get_the_old_price_while_a_refresh_is_running(self):
        cache.set("btc-quote", ({"price": PRICE, "change": 1.0}, time.time() - 90), 999)
        with prices._refresh_locks["btc-quote"], patch("investapp.prices.requests.get") as get:
            self.assertEqual(prices.get_quote()["price"], PRICE)
            get.assert_not_called()
