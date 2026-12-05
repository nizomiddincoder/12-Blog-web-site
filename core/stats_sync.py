"""Statistikani platformalardan TO'G'RIDAN-TO'G'RI API orqali oladi.

AI model (Claude) yoki Composio ishlatilmaydi — shuning uchun token sarflanmaydi.
Hozircha: Instagram Graph API (akkaunt ulangan bo'lishi kerak) va Telegram Bot API.
"""
import logging
from datetime import timedelta

from django.utils import timezone

from .publishers import PublishError
from .publishers.base import http
from .publishers.instagram import InstagramPublisher
from .stats_models import StatSnapshot

log = logging.getLogger("core.stats")

STAT_PLATFORMS = ("instagram",)


class StatsError(Exception):
    pass


def instagram_account():
    """Ulangan, muddati o'tmagan Instagram akkaunti (kerak bo'lsa tokenni yangilaydi)."""
    try:
        return InstagramPublisher()._account()
    except PublishError as exc:
        raise StatsError(str(exc)) from None


def ig_get(path, account, **params):
    """Instagram Graph API GET so'rovi."""
    params["access_token"] = account.access_token
    url = InstagramPublisher()._url(path)
    return http("GET", url, secrets=(account.access_token,), params=params).json()


def sync_instagram():
    """Akkaunt darajasidagi ko'rsatkichlar: obunachilar, postlar soni, oxirgi 5 ta postning o'rtacha like/komment."""
    account = instagram_account()
    me = ig_get("me", account, fields="followers_count,media_count")
    recent = ig_get("me/media", account, fields="like_count,comments_count", limit=5).get("data") or []

    rows = []
    for metric in ("followers_count", "media_count"):
        value = me.get(metric)
        if isinstance(value, (int, float)):
            rows.append(("instagram", metric.replace("_count", ""), float(value)))
    likes = [m["like_count"] for m in recent if isinstance(m.get("like_count"), int)]
    comments = [m["comments_count"] for m in recent if isinstance(m.get("comments_count"), int)]
    if likes:
        rows.append(("instagram", "avg_likes_last5", sum(likes) / len(likes)))
    if comments:
        rows.append(("instagram", "avg_comments_last5", sum(comments) / len(comments)))
    return rows


def sync():
    """Akkaunt statistikasini bir marta oladi va saqlaydi. Qaytaradi: saqlangan qatorlar soni."""
    rows = sync_instagram()
    if not rows:
        raise StatsError("Instagram'dan ko'rsatkich olinmadi — akkaunt ulanganini tekshiring.")
    StatSnapshot.objects.bulk_create([
        StatSnapshot(platform=p, metric=m, value=v) for p, m, v in rows
    ])
    log.info("Statistika yangilandi: %s ta ko'rsatkich", len(rows))
    return len(rows)


def sync_telegram():
    """Telegram kanal obunachilari sonini (Bot API orqali) saqlaydi."""
    from django.conf import settings

    from .publishers.telegram import call

    if not settings.TELEGRAM_BOT_TOKEN or not settings.TELEGRAM_CHANNEL_ID:
        return 0
    count = call("getChatMemberCount", data={"chat_id": settings.TELEGRAM_CHANNEL_ID})
    StatSnapshot.objects.create(platform="telegram", metric="subscribers", value=float(count))
    return 1


def is_stale(hours=20, platform=None):
    """Oxirgi yangilanish shu vaqtdan eski bo'lsa True.

    platform berilmasa, faqat API orqali yangilanadigan platformalar hisobga olinadi —
    Telegram'ning yangi yozuvi kunlik yangilanishni bloklamasligi kerak.
    """
    qs = StatSnapshot.objects.all()
    if platform:
        qs = qs.filter(platform=platform)
    else:
        qs = qs.filter(platform__in=STAT_PLATFORMS)
    last = qs.order_by("-fetched_at").first()
    return not last or last.fetched_at < timezone.now() - timedelta(hours=hours)
