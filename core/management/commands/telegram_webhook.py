from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.urls import reverse

from core.publishers import PublishError
from core.publishers.telegram import call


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
                info = call("getWebhookInfo")
                self.stdout.write(f"URL: {info.get('url') or '—'}")
                self.stdout.write(f"Oxirgi xato: {info.get('last_error_message') or '—'}")
                return
            if options["delete"]:
                call("deleteWebhook")
                self.stdout.write("Webhook o'chirildi.")
                return
            if not settings.SITE_URL:
                raise CommandError("SITE_URL ko'rsatilmagan (internetdagi sayt manzili kerak).")
            if not settings.TELEGRAM_WEBHOOK_SECRET:
                raise CommandError("TELEGRAM_WEBHOOK_SECRET ko'rsatilmagan.")
            url = settings.SITE_URL + reverse("telegram_webhook")
            call("setWebhook", data={
                "url": url,
                "secret_token": settings.TELEGRAM_WEBHOOK_SECRET,
                "allowed_updates": '["message","callback_query","chat_member"]',
            })
            self.stdout.write(f"Webhook o'rnatildi: {url}")
            self.stdout.write("Eslatma: bot kanalda admin bo'lishi va 'taklif havolalarini yaratish' huquqiga ega bo'lishi kerak.")
        except PublishError as exc:
            raise CommandError(f"Xatolik: {exc}")
