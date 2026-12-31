from decimal import Decimal

from django.contrib import messages
from django.contrib.auth import authenticate, login
from django.contrib.auth.models import User
from django.contrib.auth.decorators import login_required
from django.db.models import DecimalField, ExpressionWrapper, F, Value
from django.http import HttpResponse, JsonResponse
from django.shortcuts import redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_GET, require_POST

from .bots import take_turn
from . import throttle
from .forms import RecoveryForm, SignupForm, TradeForm
from .models import STARTING_CASH, Account, Trade, TradeError
from .prices import RANGES, get_history, get_quote

LEADERBOARD_SIZE = 25
FEED_SIZE = 12


def index(request):
    return render(request, "investapp/index.html", {
        "quote": get_quote(),
        "starting": STARTING_CASH,
    })


def signup_view(request):
    if request.user.is_authenticated:
        return redirect("dashboard")
    form = SignupForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        user = form.save()
        login(request, user)
        request.session["recovery_code"] = Account.for_user(user).new_recovery_code()
        return redirect("recovery_code")
    return render(request, "investapp/signup.html", {"form": form, "starting": STARTING_CASH})


@never_cache
@login_required
def recovery_code(request):
    """Show a new code until the player says it's saved, or make a new one."""
    error = ""
    if request.method == "POST":
        if "saved" in request.POST:
            request.session.pop("recovery_code", None)
            return redirect("dashboard")
        name = request.user.get_username()
        if authenticate(request, username=name, password=request.POST.get("password", "")) == request.user:
            request.session["recovery_code"] = Account.for_user(request.user).new_recovery_code()
            return redirect("recovery_code")
        error = "That password isn't right."
    return render(request, "investapp/recovery_code.html", {
        "code": request.session.get("recovery_code"), "error": error,
    })


@never_cache
@sensitive_post_parameters()
def recover(request):
    """Set a new password with a recovery code, for people who are locked out."""
    if request.user.is_authenticated:
        return redirect("dashboard")
    if request.method != "POST":
        return render(request, "investapp/recover.html", {"form": RecoveryForm(None)})

    username = request.POST.get("username", "").strip()
    account = Account.objects.select_related("user").filter(
        user__username=username, user__is_active=True, user__is_staff=False, is_bot=False
    ).first()
    form = RecoveryForm(account.user if account else User(username=username), request.POST)
    if form.is_valid():
        if throttle.is_blocked("recovery", username):
            form.add_error(None, "Too many wrong tries. Wait 15 minutes and try again.")
        elif not account or not account.check_recovery_code(form.cleaned_data["code"]):
            throttle.record_failure("recovery", username)
            form.add_error(None, "That username and recovery code don't match.")
        else:
            user = form.save()
            throttle.clear("recovery", username)
            throttle.clear("login", username)
            login(request, user)
            request.session["recovery_code"] = account.new_recovery_code()  # each code works once
            messages.success(request, "Your password has been changed.")
            return redirect("recovery_code")
    return render(request, "investapp/recover.html", {"form": form})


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
    return render(request, "investapp/buy_bitcoin.html")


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
