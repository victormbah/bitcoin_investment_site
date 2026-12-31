"""House bots that trade demo money at the live price, so the board stays lively.

They are always labelled "Bot" on the site and follow the simple rules below. There is no
scheduler: a bot takes a turn when someone is looking at the leaderboard.
"""
import random
from decimal import Decimal

from django.contrib.auth.models import User
from django.core.cache import cache
from django.db import transaction

from .models import CENT, MIN_TRADE_USD, Account, Trade, TradeError

SECONDS_BETWEEN_TRADES = 40
TRADES_KEPT_PER_BOT = 50


def steady(account, quote):
    return Trade.BUY, Decimal(25)


def trend(account, quote):
    return Trade.BUY if quote["change"] >= 0 else Trade.SELL, None


def contrarian(account, quote):
    return Trade.SELL if quote["change"] >= 0 else Trade.BUY, None


def coin_flip(account, quote):
    return random.choice([Trade.BUY, Trade.SELL]), None


def balanced(account, quote):
    return Trade.BUY if account.cash > account.btc_value(quote["price"]) else Trade.SELL, None


# Signup doesn't allow spaces in usernames, so players can't take or copy these names.
BOTS = {
    "Steady Bot": steady,
    "Trend Bot": trend,
    "Contrarian Bot": contrarian,
    "Coin Flip Bot": coin_flip,
    "Balanced Bot": balanced,
}


def _account(name):
    user, created = User.objects.get_or_create(username=name)
    if created:
        user.set_unusable_password()
        user.save()
    account = Account.for_user(user)
    if not account.is_bot:
        account.is_bot = True
        account.save(update_fields=["is_bot"])
    return account


def take_turn(quote):
    """Let one random bot trade, at most once every SECONDS_BETWEEN_TRADES."""
    if not quote or not quote["fresh"] or not cache.add("bot-turn", True, SECONDS_BETWEEN_TRADES):
        return
    name = random.choice(list(BOTS))
    with transaction.atomic():
        account = _account(name)
        side, usd = BOTS[name](account, quote)
        if side == Trade.SELL and account.btc_value(quote["price"]) < MIN_TRADE_USD:
            side = Trade.BUY
        available = account.cash if side == Trade.BUY else account.btc_value(quote["price"])
        if usd is None:
            usd = (available * Decimal(random.randint(2, 12)) / 100).quantize(CENT)
        try:
            Account.trade(account.user, side, quote["price"], max(usd, MIN_TRADE_USD))
        except TradeError:
            return  # out of cash; another bot gets the next turn
        old = Trade.objects.filter(user=account.user).values_list("id", flat=True)[TRADES_KEPT_PER_BOT:]
        Trade.objects.filter(id__in=list(old)).delete()
