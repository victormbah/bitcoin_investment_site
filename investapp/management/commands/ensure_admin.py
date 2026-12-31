import os

from django.contrib.auth.models import User
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = "Create the first admin from ADMIN_USERNAME and ADMIN_PASSWORD. Never changes an existing user."

    def handle(self, *args, **options):
        username = os.environ.get("ADMIN_USERNAME", "").strip()
        password = os.environ.get("ADMIN_PASSWORD", "")
        if not username or not password:
            self.stdout.write("No admin requested.")
            return
        # Problems are reported, not raised, so a bad value can't take the site down.
        existing = User.objects.filter(username__iexact=username).first()
        if existing:
            if existing.is_superuser:
                self.stdout.write("Admin already exists; nothing changed.")
            else:
                self.stderr.write("A player already has the ADMIN_USERNAME. Choose another name.")
            return
        try:
            User.username_validator(username)
            validate_password(password, User(username=username))
        except ValidationError as exc:
            self.stderr.write("Admin not created: " + " ".join(exc.messages))
            return
        User.objects.create_superuser(username=username, password=password)
        self.stdout.write("Admin created. You can now remove ADMIN_PASSWORD.")
