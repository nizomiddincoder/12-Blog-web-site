"""Telegram Bot API uchun minimal mijoz (konkurs boti ishlatadi)."""
import time

import requests
from django.conf import settings


class PublishError(Exception):
    """Telegram API xatosi."""


def _redact(text):
    token = settings.TELEGRAM_BOT_TOKEN
    return text.replace(token, "***") if token else text


def call(method, data=None, retries=3):
    token = settings.TELEGRAM_BOT_TOKEN
    if not token:
        raise PublishError("TELEGRAM_BOT_TOKEN ko'rsatilmagan.")
    url = f"{settings.TELEGRAM_API_BASE}/bot{token}/{method}"

    for attempt in range(retries + 1):
        try:
            response = requests.post(url, data=data, timeout=(20, 60))
        except requests.RequestException as exc:
            if attempt < retries:
                time.sleep(3 * (attempt + 1))
                continue
            raise PublishError(_redact(f"Telegram bilan aloqa o'rnatilmadi: {exc}")) from None

        try:
            payload = response.json()
        except ValueError:
            raise PublishError(f"Telegram noto'g'ri javob qaytardi (HTTP {response.status_code}).") from None

        if payload.get("ok"):
            return payload["result"]

        retry_after = (payload.get("parameters") or {}).get("retry_after")
        if retry_after and attempt < retries:
            time.sleep(int(retry_after) + 1)
            continue
        raise PublishError(_redact(payload.get("description") or f"HTTP {response.status_code}"))
