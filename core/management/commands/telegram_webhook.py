import json
import re

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.urls import reverse

from core.telegram_api import PublishError, call

# Telegram secret_token faqat shu belgilarni qabul qiladi (1–256 ta)
SECRET_RE = re.compile(r"^[A-Za-z0-9_-]{1,256}$")


def webhook_url():
    return settings.SITE_URL + reverse("telegram_webhook")


class Command(BaseCommand):
    help = (
        "Bot webhook'ini Telegram'da o'rnatadi (SITE_URL va TELEGRAM_WEBHOOK_SECRET kerak). "
        "--info: joriy holatni ko'rsatadi, --delete: webhook'ni o'chiradi."
    )

    def add_arguments(self, parser):
        parser.add_argument("--info", action="store_true", help="Joriy webhook holatini ko'rsatish")
        parser.add_argument("--delete", action="store_true", help="Webhook'ni o'chirish")

    def handle(self, *args, **options):
        try:
            if options["info"]:
                return self.show_info()
            if options["delete"]:
                call("deleteWebhook")
                self.stdout.write("Webhook o'chirildi.")
                return
            if not settings.TELEGRAM_BOT_TOKEN:
                raise CommandError("TELEGRAM_BOT_TOKEN ko'rsatilmagan.")
            if not settings.SITE_URL:
                raise CommandError("SITE_URL ko'rsatilmagan (internetdagi sayt manzili kerak).")
            if not settings.SITE_URL.startswith("https://"):
                raise CommandError(f"Telegram faqat https manzilni qabul qiladi: {settings.SITE_URL}")
            secret = settings.TELEGRAM_WEBHOOK_SECRET
            if not secret:
                raise CommandError("TELEGRAM_WEBHOOK_SECRET ko'rsatilmagan.")
            if not SECRET_RE.match(secret):
                raise CommandError(
                    "TELEGRAM_WEBHOOK_SECRET faqat lotin harflari, raqamlar, '_' va '-' dan iborat bo'lishi kerak."
                )
            url = webhook_url()
            call("setWebhook", data={
                "url": url,
                "secret_token": secret,
                "allowed_updates": '["message","callback_query","chat_member"]',
            })
            # "/" menyusidagi buyruqlar (natijam, reyting, ...)
            from core.telegram_contest import BOT_COMMANDS

            call("setMyCommands", data={"commands": json.dumps(BOT_COMMANDS)})
            me = call("getMe")
            self.stdout.write(f"Webhook o'rnatildi: {url} (bot: @{me.get('username', '?')})")
            self.stdout.write("Eslatma: bot kanalda admin bo'lishi va 'taklif havolalarini yaratish' huquqiga ega bo'lishi kerak.")
        except PublishError as exc:
            raise CommandError(f"Xatolik: {exc}")

    def show_info(self):
        info = call("getWebhookInfo")
        current = info.get("url") or ""
        self.stdout.write(f"URL: {current or '—'}")
        if settings.SITE_URL:
            expected = webhook_url()
            if current != expected:
                self.stdout.write(f"DIQQAT: kutilgan manzil {expected} — `python manage.py telegram_webhook` ni ishga tushiring.")
        self.stdout.write(f"Navbatdagi yangilanishlar: {info.get('pending_update_count', 0)}")
        self.stdout.write(f"Oxirgi xato: {info.get('last_error_message') or '—'}")
