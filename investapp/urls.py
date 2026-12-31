from django.contrib.auth.views import LoginView, LogoutView
from django.urls import path

from . import views
from .forms import LoginForm

urlpatterns = [
    path("", views.index, name="home"),
    path("signup/", views.signup_view, name="signup"),
    path(
        "login/",
        LoginView.as_view(template_name="investapp/login.html", authentication_form=LoginForm, redirect_authenticated_user=True),
        name="login",
    ),
    path("logout/", LogoutView.as_view(), name="logout"),
    path("recover/", views.recover, name="recover"),
    path("recovery-code/", views.recovery_code, name="recovery_code"),
    path("dashboard/", views.dashboard, name="dashboard"),
    path("trade/", views.trade, name="trade"),
    path("reset/", views.reset, name="reset"),
    path("leaderboard/", views.leaderboard, name="leaderboard"),
    path("leaderboard/live/", views.leaderboard_live, name="leaderboard_live"),
    path("buy-bitcoin/", views.buy_bitcoin, name="buy_bitcoin"),
    path("api/price/", views.api_price, name="api_price"),
    path("api/history/", views.api_history, name="api_history"),
    path("healthz", views.healthz, name="healthz"),
]
