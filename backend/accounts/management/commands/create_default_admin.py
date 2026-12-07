import os

from django.core.management.base import BaseCommand

from accounts.models import User


class Command(BaseCommand):
    help = "Create the default admin account if no admin exists."

    def add_arguments(self, parser):
        parser.add_argument("--email", default=os.getenv("DEFAULT_ADMIN_EMAIL", "admin@training.local"))
        parser.add_argument("--password", default=os.getenv("DEFAULT_ADMIN_PASSWORD", "Admin@123"))

    def handle(self, *args, **opts):
        if User.objects.filter(role=User.Role.ADMIN).exists():
            self.stdout.write("An admin already exists - nothing to do.")
            return
        User.objects.create_superuser(
            email=opts["email"], password=opts["password"], first_name="System", last_name="Admin"
        )
        self.stdout.write(self.style.SUCCESS(f"Admin created: {opts['email']} / {opts['password']}"))
