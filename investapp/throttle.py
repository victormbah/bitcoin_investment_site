"""Slow down guessing of passwords and recovery codes."""
import hashlib

from django.contrib.auth.backends import ModelBackend
from django.core.cache import cache

MAX_FAILURES = 10
WINDOW_SECONDS = 15 * 60


def _key(kind, username):
    digest = hashlib.sha256((username or "").strip().lower().encode()).hexdigest()
    return f"failures:{kind}:{digest}"


def is_blocked(kind, username):
    return cache.get(_key(kind, username), 0) >= MAX_FAILURES


def record_failure(kind, username):
    key = _key(kind, username)
    if not cache.add(key, 1, WINDOW_SECONDS):
        try:
            cache.incr(key)
        except ValueError:  # expired in between
            cache.set(key, 1, WINDOW_SECONDS)


def clear(kind, username):
    cache.delete(_key(kind, username))


class ThrottledBackend(ModelBackend):
    """Normal password login (site and admin) that pauses after repeated failures."""

    def authenticate(self, request, username=None, password=None, **kwargs):
        if username is None or password is None:
            return None
        if is_blocked("login", username):
            return None
        user = super().authenticate(request, username=username, password=password, **kwargs)
        if user is None:
            record_failure("login", username)
        else:
            clear("login", username)
        return user
