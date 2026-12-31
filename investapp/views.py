from decimal import Decimal

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth.decorators import login_required
from django.db.models import DecimalField, ExpressionWrapper, F, Value
from django.http import HttpResponse, JsonResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_GET, require_POST

from .bots import take_turn
from .forms import SignupForm, TradeForm
from .models import STARTING_CASH, Account, Trade, TradeError
from .prices import RANGES, get_history, get_quote

LEADERBOARD_SIZE = 25
FEED_SIZE = 12


def index(request):
    return render(request, "investapp/index.html", {
        "quote": get_quote(),
        "starting": STARTING_CASH,
        "provider": settings.BUY_BITCOIN_PROVIDER,
    })


def signup_view(request):
    if request.user.is_authenticated:
        return redirect("dashboard")
    form = SignupForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        user = form.save()
        Account.for_user(user)
        login(request, user)
        return redirect("dashboard")
    return render(request, "investapp/signup.html", {"form": form, "starting": STARTING_CASH})


@login_required
def dashboard(request):
    account = Account.for_user(request.user)
    quote = get_quote()
    context = {
        "account": account,
        "quote": quote,
        "starting": STARTING_CASH,
        "trades": Trade.objects.filter(user=request.user)[:50],
    }
    if quote:
        total = account.total_value(quote["price"])
        context.update(
            total=total,
            btc_value=account.btc_value(quote["price"]),
            profit=total - STARTING_CASH,
            profit_pct=(total - STARTING_CASH) / STARTING_CASH * 100,
        )
    return render(request, "investapp/dashboard.html", context)


@login_required
@require_POST
def trade(request):
    form = TradeForm(request.POST)
    if not form.is_valid():
        messages.error(request, next(iter(form.errors.values()))[0])
        return redirect("dashboard")

    quote = get_quote()
    if not quote or not quote["fresh"]:
        messages.error(request, "The live price is unavailable, so trading is paused. Try again in a minute.")
        return redirect("dashboard")

    data = form.cleaned_data
    try:
        done = Account.trade(
            request.user, data["side"], quote["price"], data["amount"], data["everything"]
        )
    except TradeError as exc:
        messages.error(request, str(exc))
    else:
        verb = "Bought" if done.side == Trade.BUY else "Sold"
        messages.success(
            request, f"{verb} {done.btc:.8f} BTC for ${done.usd:,.2f} at ${done.price:,.2f}."
        )
    return redirect("dashboard")


@login_required
@require_POST
def reset(request):
    Account.reset(request.user)
    messages.success(request, f"Portfolio reset. You have ${STARTING_CASH:,.0f} to trade with again.")
    return redirect("dashboard")


def _board_context(request):
    quote = get_quote()
    take_turn(quote)
    rows = []
    if quote:
        total = ExpressionWrapper(
            F("cash") + F("btc") * Value(quote["price"], output_field=DecimalField(max_digits=14, decimal_places=2)),
            output_field=DecimalField(max_digits=30, decimal_places=10),
        )
        accounts = (
            Account.objects.filter(user__trade__isnull=False, user__is_active=True)
            .distinct()
            .select_related("user")
            .annotate(total=total)
            .order_by("-total", "user_id")[:LEADERBOARD_SIZE]
        )
        for account in accounts:
            value = account.total_value(quote["price"])
            rows.append({
                "name": account.user.username,
                "is_me": account.user_id == request.user.id,
                "is_bot": account.is_bot,
                "total": value,
                "pct": (value - STARTING_CASH) / STARTING_CASH * Decimal(100),
            })
    feed = Trade.objects.filter(user__is_active=True).select_related("user__account")[:FEED_SIZE]
    return {"rows": rows, "feed": feed, "quote": quote, "starting": STARTING_CASH}


@login_required
def leaderboard(request):
    return render(request, "investapp/leaderboard.html", _board_context(request))


@login_required
@require_GET
def leaderboard_live(request):
    """Just the board and feed, for the page to refresh itself."""
    return render(request, "investapp/_board.html", _board_context(request))


def buy_bitcoin(request):
    return render(request, "investapp/buy_bitcoin.html", {
        "provider": settings.BUY_BITCOIN_PROVIDER,
        "provider_url": settings.BUY_BITCOIN_URL,
        "is_partner": bool(settings.BUY_BITCOIN_PARTNER_URL),
    })


@require_GET
def api_price(request):
    quote = get_quote()
    if not quote:
        return JsonResponse({"error": "unavailable"}, status=503)
    return JsonResponse({"price": float(quote["price"]), "change": quote["change"], "fresh": quote["fresh"]})


@require_GET
def api_history(request):
    days = request.GET.get("days", "30")
    if days not in {str(d) for d in RANGES}:
        return JsonResponse({"error": "unsupported range"}, status=400)
    points = get_history(int(days))
    if not points:
        return JsonResponse({"error": "unavailable"}, status=503)
    return JsonResponse({"points": points})


def healthz(request):
    return HttpResponse("ok", content_type="text/plain")
