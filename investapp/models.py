import secrets
from decimal import ROUND_DOWN, ROUND_HALF_UP, Decimal

from django.conf import settings
from django.contrib.auth.hashers import check_password, make_password
from django.db import models, transaction

STARTING_CASH = Decimal("10000.00")
MIN_TRADE_USD = Decimal("1.00")
CENT = Decimal("0.01")
SATOSHI = Decimal("0.00000001")


RECOVERY_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"  # no look-alikes such as O and 0


class TradeError(Exception):
    """A trade that cannot go ahead; the message is safe to show to the user."""


class Account(models.Model):
    """A user's play-money portfolio. No real funds are ever involved."""

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    cash = models.DecimalField(max_digits=16, decimal_places=2, default=STARTING_CASH)
    btc = models.DecimalField(max_digits=18, decimal_places=8, default=Decimal("0"))
    # What the BTC currently held cost, used for the average buy price.
    cost_basis = models.DecimalField(max_digits=16, decimal_places=2, default=Decimal("0"))
    is_bot = models.BooleanField(default=False)  # always shown to players as a bot
    recovery_hash = models.CharField(max_length=128, blank=True, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.user} (simulated)"

    @property
    def average_buy_price(self):
        return self.cost_basis / self.btc if self.btc else None

    def btc_value(self, price):
        return (self.btc * price).quantize(CENT, ROUND_HALF_UP)

    def total_value(self, price):
        return self.cash + self.btc_value(price)

    def new_recovery_code(self):
        """Replace the recovery code and return the new one. Only its hash is stored."""
        code = "".join(secrets.choice(RECOVERY_ALPHABET) for _ in range(20))
        self.recovery_hash = make_password(code)
        self.save(update_fields=["recovery_hash"])
        return "-".join(code[i:i + 4] for i in range(0, 20, 4))

    def check_recovery_code(self, code):
        cleaned = "".join(c for c in code.upper() if c.isalnum())
        return bool(self.recovery_hash) and check_password(cleaned, self.recovery_hash)

    @classmethod
    def for_user(cls, user):
        return cls.objects.get_or_create(user=user)[0]

    @classmethod
    @transaction.atomic
    def trade(cls, user, side, price, usd=None, everything=False):
        """Buy or sell at `price`. `usd` is the dollar amount, unless `everything`."""
        cls.for_user(user)
        account = cls.objects.select_for_update().get(user=user)
        buying = side == Trade.BUY

        if everything:
            usd = account.cash if buying else account.btc_value(price)
        if usd < MIN_TRADE_USD and not (everything and not buying and account.btc):
            raise TradeError(f"The smallest trade is ${MIN_TRADE_USD}.")

        if buying:
            if usd > account.cash:
                raise TradeError(f"You only have ${account.cash:,.2f} to spend.")
            btc = (usd / price).quantize(SATOSHI, ROUND_DOWN)
            account.cash -= usd
            account.btc += btc
            account.cost_basis += usd
        else:
            btc = account.btc if everything else (usd / price).quantize(SATOSHI, ROUND_DOWN)
            if not account.btc:
                raise TradeError("You don't hold any BTC to sell.")
            if usd > account.btc_value(price):
                raise TradeError(
                    f"Your BTC is worth ${account.btc_value(price):,.2f}. Enter that much or less."
                )
            btc = min(btc, account.btc)  # the value shown may be rounded up by under a cent
            sold_cost = (account.cost_basis * btc / account.btc).quantize(CENT)
            account.cash += usd
            account.btc -= btc
            account.cost_basis = account.cost_basis - sold_cost if account.btc else Decimal("0")

        account.save()
        return Trade.objects.create(user=user, side=side, usd=usd, btc=btc, price=price)

    @classmethod
    @transaction.atomic
    def reset(cls, user):
        cls.for_user(user)
        account = cls.objects.select_for_update().get(user=user)
        account.cash, account.btc, account.cost_basis = STARTING_CASH, Decimal("0"), Decimal("0")
        account.save()
        Trade.objects.filter(user=user).delete()


class Trade(models.Model):
    BUY, SELL = "buy", "sell"

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    side = models.CharField(max_length=4, choices=[(BUY, "Buy"), (SELL, "Sell")])
    usd = models.DecimalField(max_digits=16, decimal_places=2)
    btc = models.DecimalField(max_digits=18, decimal_places=8)
    price = models.DecimalField(max_digits=14, decimal_places=2)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]

    def __str__(self):
        return f"{self.user} {self.side} {self.btc} BTC (simulated)"


class Investment(models.Model):
    """Legacy: rows from before the simulator. Nothing reads or writes these."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    amount_usd = models.FloatField()
    btc_rate = models.FloatField(default=0.0)
    confirmed = models.BooleanField(default=False)
    timestamp = models.DateTimeField(auto_now_add=True)
