"""Har bir Instagram postining statistikasini API orqali yig'adi (token sarflanmaydi).

Qoida:
  * faqat Instagram (post ID bor va akkaunt API'si orqali o'qish mumkin);
  * post yuborilganidan keyin 30 kun ichida;
  * 1-haftada kuniga bir marta, keyin haftada bir marta;
  * 30 kundan keyin yangilanmaydi, oxirgi qiymat qoladi.
"""
import logging
from datetime import timedelta

from django.utils import timezone

from . import stats_sync
from .models import PostDelivery
from .publishers import PublishError
from .stats_models import PostStat

log = logging.getLogger("core.post_stats")

TRACK_DAYS = 30
DAILY_DAYS = 7
PLATFORMS = ("instagram",)
TOLERANCE = timedelta(hours=1)


def due_targets(now=None):
    """Hozir yangilanishi kerak bo'lgan (delivery) yozuvlari."""
    now = now or timezone.now()
    deliveries = PostDelivery.objects.filter(
        status=PostDelivery.Status.SENT,
        platform__in=PLATFORMS,
        sent_at__gte=now - timedelta(days=TRACK_DAYS),
    ).exclude(external_ids=[])
    targets = []
    for d in deliveries:
        age = now - d.sent_at
        interval = timedelta(days=1) if age <= timedelta(days=DAILY_DAYS) else timedelta(days=7)
        last = PostStat.objects.filter(post_id=d.post_id, platform=d.platform,
                                       external_id=d.external_ids[0]).order_by("-fetched_at").first()
        if last is None or now - last.fetched_at >= interval - TOLERANCE:
            targets.append(d)
    return targets


def fetch_post(media_id, account):
    """Bitta media uchun like va komment soni: [(metric, value)]."""
    data = stats_sync.ig_get(media_id, account, fields="like_count,comments_count")
    rows = []
    for api_field, metric in (("like_count", "likes"), ("comments_count", "comments")):
        value = data.get(api_field)
        if isinstance(value, (int, float)):
            rows.append((metric, float(value)))
    return rows


def sync_due(now=None):
    """Navbatdagi postlar statistikasini yangilaydi. Qaytaradi: saqlangan qatorlar soni."""
    targets = due_targets(now)
    if not targets:
        return 0
    account = stats_sync.instagram_account()  # akkaunt ulanmagan bo'lsa StatsError
    created = []
    for d in targets:
        try:
            rows = fetch_post(d.external_ids[0], account)
        except PublishError as exc:  # bitta post (masalan, o'chirilgan) butun yangilanishni to'xtatmasin
            log.warning("Post %s statistikasi olinmadi: %s", d.post_id, exc)
            continue
        created += [
            PostStat(post_id=d.post_id, platform=d.platform, external_id=d.external_ids[0], metric=m, value=v)
            for m, v in rows
        ]
    PostStat.objects.bulk_create(created)
    log.info("Post statistikasi yangilandi: %s ta ko'rsatkich, %s ta post", len(created), len(targets))
    return len(created)
