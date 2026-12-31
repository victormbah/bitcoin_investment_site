import os

from django.apps import AppConfig
from django.core.management import call_command
from django.db.models.signals import post_migrate


def create_first_admin(**kwargs):
    if os.environ.get("ADMIN_USERNAME") and os.environ.get("ADMIN_PASSWORD"):
        call_command("ensure_admin")


class InvestappConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "investapp"

    def ready(self):
        # Runs after every "migrate", which the site does each time it is deployed.
        post_migrate.connect(create_first_admin, sender=self)
