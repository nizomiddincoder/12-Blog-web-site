"""Telegram konkursi: konkurs, ishtirokchi va referallar."""
from django.conf import settings
from django.db import models
from django.utils import timezone


class Contest(models.Model):
    name = models.CharField("Konkurs nomi", max_length=160)
    channel_id = models.CharField(
        "Kanal (@username yoki -100… ID)", max_length=80, blank=True,
        help_text="Bo'sh qoldirsangiz TELEGRAM_CHANNEL_ID ishlatiladi. Bot shu kanalda admin bo'lishi kerak.",
    )
    description = models.TextField(
        "Maqsad haqida matn", blank=True,
        help_text="Ishtirokchi /start bosganda ko'radigan matn: konkursning maqsadi va ma'lumotlar qanday ishlatilishi.",
    )
    is_active = models.BooleanField(
        "Faol", default=False,
        help_text="Bir vaqtda faqat bitta konkurs faol bo'lishi kerak. Yangisini faollashtirsangiz, eski avtomatik o'chadi.",
    )
    starts_at = models.DateTimeField("Boshlanish", default=timezone.now)
    ends_at = models.DateTimeField("Tugash", null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Konkurs"
        verbose_name_plural = "Konkurslar"
        ordering = ["-created_at"]

    def __str__(self):
        return self.name

    @property
    def chat(self):
        return self.channel_id or settings.TELEGRAM_CHANNEL_ID

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        if self.is_active:
            Contest.objects.exclude(pk=self.pk).filter(is_active=True).update(is_active=False)

    @classmethod
    def active(cls):
        return cls.objects.filter(is_active=True).first()


class Participant(models.Model):
    class State(models.TextChoices):
        CONSENT = "consent", "Rozilik kutilmoqda"
        NAME = "name", "Ism kutilmoqda"
        PHONE = "phone", "Telefon kutilmoqda"
        DONE = "done", "Ro'yxatdan o'tdi"

    contest = models.ForeignKey(Contest, on_delete=models.CASCADE, related_name="participants", verbose_name="Konkurs")
    telegram_id = models.BigIntegerField("Telegram ID")
    username = models.CharField("Telegram username", max_length=64, blank=True)
    first_name = models.CharField("Ism", max_length=120, blank=True)
    last_name = models.CharField("Familiya", max_length=120, blank=True)
    phone = models.CharField("Telefon", max_length=20, blank=True)
    state = models.CharField("Holat", max_length=10, choices=State.choices, default=State.CONSENT)
    referred_by = models.ForeignKey(
        "self", null=True, blank=True, on_delete=models.SET_NULL, related_name="invited_by_me",
        verbose_name="Kim taklif qilgan",
    )
    invite_link = models.CharField("Shaxsiy kanal havolasi", max_length=200, blank=True)
    consent_at = models.DateTimeField("Rozilik vaqti", null=True, blank=True)
    created_at = models.DateTimeField("Qo'shilgan", auto_now_add=True)

    class Meta:
        verbose_name = "Ishtirokchi"
        verbose_name_plural = "Ishtirokchilar"
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["contest", "telegram_id"], name="unique_participant_per_contest"),
        ]

    def __str__(self):
        return self.full_name or self.username or str(self.telegram_id)

    @property
    def full_name(self):
        return " ".join(p for p in (self.first_name, self.last_name) if p)

    @property
    def personal_link(self):
        """Do'stlar bot orqali ro'yxatdan o'tishi uchun havola (bot username ga bog'liq)."""
        from .telegram_contest import bot_username

        return f"https://t.me/{bot_username()}?start=r_{self.pk}" if self.pk else ""


class Referral(models.Model):
    """Kanalga shu ishtirokchi havolasi orqali qo'shilgan odam."""

    contest = models.ForeignKey(Contest, on_delete=models.CASCADE, related_name="referrals", verbose_name="Konkurs")
    referrer = models.ForeignKey(
        Participant, on_delete=models.CASCADE, related_name="referrals", verbose_name="Taklif qilgan",
    )
    joined_telegram_id = models.BigIntegerField("Qo'shilgan odamning Telegram ID")
    joined_name = models.CharField("Qo'shilgan odam", max_length=200, blank=True)
    joined_at = models.DateTimeField("Qo'shilgan vaqt", default=timezone.now)
    is_active = models.BooleanField("Hozir kanalda", default=True)
    left_at = models.DateTimeField("Chiqib ketgan vaqt", null=True, blank=True)

    class Meta:
        verbose_name = "Referal"
        verbose_name_plural = "Referallar"
        ordering = ["-joined_at"]
        constraints = [
            models.UniqueConstraint(fields=["contest", "joined_telegram_id"], name="unique_referral_per_contest"),
        ]

    def __str__(self):
        return f"{self.referrer} → {self.joined_name or self.joined_telegram_id}"


class BotUser(models.Model):
    """Botga yozgan har bir odam (konkursdan qat'i nazar) — rassilka shu ro'yxatga yuboriladi."""

    telegram_id = models.BigIntegerField("Telegram ID", unique=True)
    username = models.CharField("Telegram username", max_length=64, blank=True)
    first_name = models.CharField("Ism", max_length=120, blank=True)
    last_name = models.CharField("Familiya", max_length=120, blank=True)
    is_blocked = models.BooleanField(
        "Botni bloklagan", default=False, help_text="Bloklagan odamlarga rassilka yuborilmaydi.",
    )
    created_at = models.DateTimeField("Birinchi marta", auto_now_add=True)
    last_seen = models.DateTimeField("Oxirgi faollik", default=timezone.now)

    class Meta:
        verbose_name = "Bot obunachisi"
        verbose_name_plural = "Bot obunachilari"
        ordering = ["-last_seen"]

    def __str__(self):
        name = " ".join(p for p in (self.first_name, self.last_name) if p)
        return name or (f"@{self.username}" if self.username else str(self.telegram_id))

    @classmethod
    def touch(cls, user):
        """Telegram `from` obyektidan foydalanuvchini yaratadi/yangilaydi."""
        if not user or not user.get("id"):
            return None
        obj, _ = cls.objects.update_or_create(
            telegram_id=user["id"],
            defaults={
                "username": (user.get("username") or "")[:64],
                "first_name": (user.get("first_name") or "")[:120],
                "last_name": (user.get("last_name") or "")[:120],
                "is_blocked": False,
                "last_seen": timezone.now(),
            },
        )
        return obj


class InboxMessage(models.Model):
    """Obunachi botga yozgan xabar va admin javobi."""

    user = models.ForeignKey(BotUser, on_delete=models.CASCADE, related_name="messages", verbose_name="Kimdan")
    text = models.TextField("Xabar")
    created_at = models.DateTimeField("Kelgan vaqt", auto_now_add=True)
    reply_text = models.TextField(
        "Javob", blank=True,
        help_text="Javobni yozib saqlang — bot uni darhol shu odamga yuboradi.",
    )
    replied_at = models.DateTimeField("Javob yuborilgan", null=True, blank=True)

    class Meta:
        verbose_name = "Kelgan xabar"
        verbose_name_plural = "Kelgan xabarlar"
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.user}: {self.text[:40]}"


class Broadcast(models.Model):
    """Barcha bot obunachilariga yuboriladigan xabar (rassilka)."""

    class Status(models.TextChoices):
        DRAFT = "draft", "Qoralama"
        SENDING = "sending", "Yuborilmoqda"
        DONE = "done", "Yuborildi"

    text = models.TextField(
        "Xabar matni",
        help_text="HTML belgilari ishlaydi: <b>qalin</b>, <i>kursiv</i>, <a href=\"https://...\">havola</a>.",
    )
    status = models.CharField("Holat", max_length=10, choices=Status.choices, default=Status.DRAFT)
    total = models.PositiveIntegerField("Jami", default=0)
    sent = models.PositiveIntegerField("Yetkazildi", default=0)
    failed = models.PositiveIntegerField("Yetkazilmadi", default=0)
    created_at = models.DateTimeField("Yaratilgan", auto_now_add=True)
    started_at = models.DateTimeField("Boshlangan", null=True, blank=True)
    finished_at = models.DateTimeField("Tugagan", null=True, blank=True)

    class Meta:
        verbose_name = "Rassilka"
        verbose_name_plural = "Rassilkalar"
        ordering = ["-created_at"]

    def __str__(self):
        return self.text[:60]
