"""Rassilka: barcha bot obunachilariga xabar yuborish (fon oqimida, Telegram limitlariga rioya qilib)."""
import logging
import threading
import time

from django.db import close_old_connections
from django.utils import timezone

from .contest_models import BotUser, Broadcast
from .telegram_api import PublishError, call

log = logging.getLogger("core.broadcast")

# Telegram: bot sekundiga ~30 ta xabar yubora oladi — xavfsiz tomonda qolamiz
PAUSE_SECONDS = 0.05


def recipients():
    return BotUser.objects.filter(is_blocked=False).values_list("telegram_id", flat=True)


def start_broadcast(broadcast_id, background=True):
    """Qoralamani "yuborilmoqda" holatiga o'tkazadi va yuborishni boshlaydi. Ikki marta bosilsa ham bir marta ketadi."""
    total = recipients().count()
    started = Broadcast.objects.filter(pk=broadcast_id, status=Broadcast.Status.DRAFT).update(
        status=Broadcast.Status.SENDING, started_at=timezone.now(), total=total, sent=0, failed=0,
    )
    if not started:
        return False
    if background:
        threading.Thread(target=_run_in_thread, args=(broadcast_id,), name=f"broadcast-{broadcast_id}",
                         daemon=True).start()
    else:
        run(broadcast_id)
    return True


def _run_in_thread(broadcast_id):
    try:
        run(broadcast_id)
    except Exception:
        log.exception("Rassilka #%s to'xtab qoldi", broadcast_id)
    finally:
        close_old_connections()


def run(broadcast_id):
    from .telegram_contest import is_blocked_error

    b = Broadcast.objects.get(pk=broadcast_id)
    sent = failed = 0
    for i, chat_id in enumerate(list(recipients()), start=1):
        try:
            _send(chat_id, b.text)
            sent += 1
        except PublishError as exc:
            failed += 1
            if is_blocked_error(exc):
                BotUser.objects.filter(telegram_id=chat_id).update(is_blocked=True)
            else:
                log.warning("Rassilka #%s: %s ga yuborilmadi: %s", broadcast_id, chat_id, exc)
        if i % 20 == 0:  # admin sahifasida jarayon ko'rinib tursin
            Broadcast.objects.filter(pk=broadcast_id).update(sent=sent, failed=failed)
        time.sleep(PAUSE_SECONDS)
    Broadcast.objects.filter(pk=broadcast_id).update(
        sent=sent, failed=failed, status=Broadcast.Status.DONE, finished_at=timezone.now(),
    )
    log.info("Rassilka #%s tugadi: %s yetkazildi, %s yetkazilmadi", broadcast_id, sent, failed)


def _send(chat_id, text):
    # Tugmasiz: ro'yxatdan o'tayotgan odamning "telefon yuborish" tugmasini almashtirib yubormaslik uchun
    data = {"chat_id": chat_id, "text": text, "parse_mode": "HTML"}
    try:
        call("sendMessage", data=data)
    except PublishError as exc:
        if "parse" not in str(exc).lower():
            raise
        data.pop("parse_mode")  # HTML xato yozilgan bo'lsa — oddiy matn sifatida yuboramiz
        call("sendMessage", data=data)
