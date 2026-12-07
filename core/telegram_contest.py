"""Telegram bot: konkurs ishtirokchilarini ro'yxatdan o'tkazish va referallarni sanash.

Oqim:
  /start [r_<id>] → maqsad matni + rozilik → ism-familiya → telefon (tugma orqali)
  → kanal havolasi + shaxsiy referal havolasi.
  Do'st kanalga qo'shilsa (chat_member), havola egasiga xabar boradi.

Bot webhook orqali ishlaydi: POST /telegram/webhook/ (sarlavhada maxfiy kalit).
Webhook'ni o'rnatish: python manage.py telegram_webhook
"""
import html
import json
import logging
import re
import time
from urllib.parse import quote

from django.conf import settings
from django.http import HttpResponse, HttpResponseNotAllowed, HttpResponseNotFound
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt

from .contest_models import BotUser, Contest, InboxMessage, Participant, Referral
from .telegram_api import PublishError, call

log = logging.getLogger("core.contest")

_username_cache = {}
JOINED = ("member", "administrator", "creator")
LEFT = ("left", "kicked")
NAME_RE = re.compile(r"\s+")

CONSENT_KB = {"inline_keyboard": [[
    {"text": "✅ Roziman", "callback_data": "consent:yes"},
    {"text": "❌ Yo'q", "callback_data": "consent:no"},
]]}
PHONE_KB = {"keyboard": [[{"text": "📱 Telefonni yuborish", "request_contact": True}]],
            "resize_keyboard": True, "one_time_keyboard": True}
REMOVE_KB = {"remove_keyboard": True}

# Ro'yxatdan o'tgandan keyin yuboriladigan reklama posti (HTML). {link} — ishtirokchining shaxsiy referal havolasi.
PROMO_POST = (
    "🤖 <b>AI bilan pul ishlash — endi dasturchilarning ishi emas</b>\n\n"
    "Claude hozir dunyodagi eng kuchli AI'lardan biri. Uni to'g'ri ishlatganlar allaqachon:\n"
    "✅ Telegram botlar yasab, bizneslarga sotyapti\n"
    "✅ Ish jarayonlarini avtomatlashtiryapti\n"
    "✅ Kontent va videoni daqiqalarda tayyorlayapti\n\n"
    "Shu kanalda bularning hammasini <b>noldan, oddiy tilda</b> o'rgatishadi. "
    "Muallif dasturchi emas, lekin AI bilan 4 ta ishlaydigan dastur qurgan.\n\n"
    "🎁 Hozir konkurs: g'olib <b>1 oylik Claude Pro</b> obunasini bepul oladi\n"
    "📅 15-dekabr: <b>bepul ochiq dars</b>\n\n"
    "👉 <a href=\"{link}\">Qo'shilish uchun shu yerni bosing</a>"
)
# Post oldidan "yozmoqda..." necha soniya ko'rinadi
TYPING_SECONDS = 1.5
SHARE_TEXT ="🎁 1 oylik Claude Pro yutib ol va AI bilan pul ishlashni o'rgan! Qo'shil 👇"

# Ro'yxatdan o'tganlar uchun doimiy menyu (yozish maydoni ostidagi tugmalar)
BTN_STATS = "📊 Natijam"
BTN_TOP = "🏆 Reyting"
BTN_LINK = "🔗 Taklif havolam"
BTN_ABOUT = "ℹ️ Konkurs haqida"
BTN_ASK = "✍️ Savol berish"
MENU_KB = {
    "keyboard": [[{"text": BTN_STATS}, {"text": BTN_TOP}],
                 [{"text": BTN_LINK}, {"text": BTN_ABOUT}],
                 [{"text": BTN_ASK}]],
    "resize_keyboard": True, "is_persistent": True,
}
# Menyudagi "/" buyruqlari (telegram_webhook buyrug'i Telegram'ga ro'yxatdan o'tkazadi)
COMMANDS = {"/natijam": BTN_STATS, "/reyting": BTN_TOP, "/havolam": BTN_LINK, "/konkurs": BTN_ABOUT}
BOT_COMMANDS = [
    {"command": "start", "description": "Boshlash / menyu"},
    {"command": "natijam", "description": "Nechta odam qo'shdim"},
    {"command": "reyting", "description": "Eng ko'p taklif qilganlar"},
    {"command": "havolam", "description": "Taklif havolam va post"},
    {"command": "konkurs", "description": "Konkurs haqida"},
]


# --------------------------------------------------------------------------- #
#  Telegram yordamchilari
# --------------------------------------------------------------------------- #
def bot_username():
    if "name" not in _username_cache:
        _username_cache["name"] = call("getMe").get("username", "")
    return _username_cache["name"]


def send(chat_id, text, markup=None, as_html=False):
    data = {"chat_id": chat_id, "text": text}
    if as_html:
        data["parse_mode"] = "HTML"
    if markup is not None:
        data["reply_markup"] = json.dumps(markup)
    try:
        return call("sendMessage", data=data)
    except PublishError as exc:  # foydalanuvchi botni bloklagan bo'lishi mumkin — webhook buzilmasin
        log.warning("Xabar yuborilmadi (%s): %s", chat_id, exc)
        if is_blocked_error(exc):
            BotUser.objects.filter(telegram_id=chat_id).update(is_blocked=True)
        return None


def is_blocked_error(exc):
    """Foydalanuvchi botni bloklagan yoki akkaunti o'chirilgan (qayta urinish befoyda)."""
    text = str(exc).lower()
    return "blocked" in text or "deactivated" in text or "chat not found" in text


def show_typing(chat_id, seconds=TYPING_SECONDS):
    """Bot nomi ostida "yozmoqda..." ko'rsatadi va biroz kutadi (xatoda jim o'tib ketadi)."""
    try:
        call("sendChatAction", data={"chat_id": chat_id, "action": "typing"}, retries=0)
    except PublishError as exc:
        log.warning("sendChatAction: %s", exc)
        return
    time.sleep(seconds)


def answer_callback(callback_id):
    try:
        call("answerCallbackQuery", data={"callback_query_id": callback_id})
    except PublishError as exc:
        log.warning("answerCallbackQuery: %s", exc)


def invite_link_for(participant):
    """Ishtirokchining shaxsiy kanal taklif havolasi (bir marta yaratiladi, keyin qayta ishlatiladi)."""
    if participant.invite_link:
        return participant.invite_link
    result = call("createChatInviteLink", data={
        "chat_id": participant.contest.chat,
        "name": f"p{participant.pk}"[:32],
        "creates_join_request": "false",
    })
    participant.invite_link = result["invite_link"]
    participant.save(update_fields=["invite_link"])
    return participant.invite_link


def normalize_phone(raw):
    digits = re.sub(r"\D", "", raw or "")
    return f"+{digits}" if digits else ""


def valid_name(text):
    """Har qanday matn qabul qilinadi: birinchi so'z — ism, qolgani (bo'lsa) — familiya. Faqat bo'sh bo'lmasin."""
    parts = [p for p in NAME_RE.split((text or "").strip()) if p]
    if not parts:
        return None
    return parts[0][:120], " ".join(parts[1:])[:120]


# --------------------------------------------------------------------------- #
#  Oqim
# --------------------------------------------------------------------------- #
def handle_update(update):
    if "message" in update:
        handle_message(update["message"])
    elif "callback_query" in update:
        handle_callback(update["callback_query"])
    elif "chat_member" in update:
        handle_chat_member(update["chat_member"])


def _user_fields(user):
    return {
        "username": user.get("username", "")[:64],
        "first_name": user.get("first_name", "")[:120],
        "last_name": user.get("last_name", "")[:120],
    }


def handle_message(msg):
    if msg.get("chat", {}).get("type") != "private":
        return  # guruh/kanal xabarlariga javob bermaymiz
    user = msg.get("from") or {}
    chat_id = msg["chat"]["id"]
    text = (msg.get("text") or "").strip()
    bot_user = BotUser.touch(user)

    if text.startswith("/start"):
        parts = text.split(maxsplit=1)
        return start(user, chat_id, parts[1] if len(parts) > 1 else "")

    contest = Contest.active()
    if not contest:
        return save_inbox(bot_user, msg, chat_id, REMOVE_KB)
    p = Participant.objects.filter(contest=contest, telegram_id=user.get("id")).first()
    if not p:
        return send(chat_id, "Ro'yxatdan o'tish uchun /start bosing.")

    if p.state == Participant.State.CONSENT:
        return send(chat_id, "Davom etish uchun avval rozilik bildiring.", CONSENT_KB)

    if p.state == Participant.State.NAME:
        names = valid_name(text)
        if not names:
            return send(chat_id, "Ismingizni matn ko'rinishida yozib yuboring.")
        p.first_name, p.last_name = names
        p.state = Participant.State.PHONE
        p.save(update_fields=["first_name", "last_name", "state"])
        return send(chat_id, "Rahmat! Endi telefon raqamingizni yuboring — pastdagi tugmani bosing.", PHONE_KB)

    if p.state == Participant.State.PHONE:
        contact = msg.get("contact")
        if contact and contact.get("user_id") == user.get("id"):
            p.phone = normalize_phone(contact.get("phone_number"))
            p.state = Participant.State.DONE
            p.save(update_fields=["phone", "state"])
            return complete(p, with_menu=True)
        return send(chat_id, "Telefon raqamini faqat pastdagi tugma orqali yuborish mumkin.", PHONE_KB)

    # DONE: menyu tugmalari, qolgan har qanday xabar — adminga
    action = COMMANDS.get(text.split("@")[0].lower(), text)
    if action == BTN_STATS:
        return send(chat_id, stats_text(p), MENU_KB, as_html=True)
    if action == BTN_TOP:
        return send(chat_id, top_text(p), MENU_KB, as_html=True)
    if action == BTN_LINK:
        return complete(p)
    if action == BTN_ABOUT:
        return send(chat_id, about_text(contest), MENU_KB, as_html=True)
    if action == BTN_ASK:
        return send(chat_id, "Savolingiz yoki fikringizni shu yerga yozib yuboring — admin javob beradi. ✍️", MENU_KB)
    return save_inbox(bot_user, msg, chat_id, MENU_KB)


def save_inbox(bot_user, msg, chat_id, markup):
    """Obunachi yozgan xabarni admin uchun saqlaydi (admin saytdan javob beradi)."""
    text = (msg.get("text") or msg.get("caption") or "").strip()
    if not text:
        text = "[matnsiz xabar: rasm, video, ovozli xabar yoki fayl]"
    if bot_user:
        InboxMessage.objects.create(user=bot_user, text=text[:4000])
    return send(chat_id, "✅ Xabaringiz adminga yetkazildi. Javob shu yerga keladi.", markup)


def referral_count(p):
    return p.referrals.filter(is_active=True).count()


def ranking(contest):
    """Ro'yxatdan o'tganlar, kanalga qo'shgan odamlari soni bo'yicha (tenglikda — kim oldin qo'shilgan)."""
    from django.db.models import Count, Q

    return (
        Participant.objects.filter(contest=contest, state=Participant.State.DONE)
        .annotate(n=Count("referrals", filter=Q(referrals__is_active=True), distinct=True))
        .order_by("-n", "created_at")
    )


def short_name(p):
    last = f" {p.last_name[:1]}." if p.last_name else ""
    return (p.first_name or p.username or "Ishtirokchi") + last


def stats_text(p):
    count = referral_count(p)
    rows = list(ranking(p.contest).values_list("pk", "n"))
    place = next((i for i, (pk, _) in enumerate(rows, start=1) if pk == p.pk), len(rows))
    lines = [
        f"👤 {html.escape(p.full_name or short_name(p))}",
        f"✅ Kanalga qo'shganlaringiz: <b>{count}</b> ta",
        f"🏆 Reytingdagi o'rningiz: <b>{place}</b> / {len(rows)}" if count else "🏆 Reytingga kirish uchun kamida 1 do'stingizni taklif qiling.",
    ]
    if place > 1 and count:
        gap = rows[place - 2][1] - count + 1
        lines.append(f"⬆️ Bir pog'ona ko'tarilish uchun yana {gap} ta odam kerak.")
    return "\n".join(lines)


def top_text(p, limit=10):
    medals = {1: "🥇", 2: "🥈", 3: "🥉"}
    rows = [x for x in ranking(p.contest)[:limit] if x.n > 0]
    if not rows:
        return "Hali hech kim do'st taklif qilmagan — birinchi bo'ling! 🔗 Taklif havolam tugmasini bosing."
    lines = ["🏆 <b>Eng ko'p taklif qilganlar</b>\n"]
    for i, x in enumerate(rows, start=1):
        me = " ← siz" if x.pk == p.pk else ""
        lines.append(f"{medals.get(i, f'{i}.')} {html.escape(short_name(x))} — {x.n} ta{me}")
    return "\n".join(lines)


def about_text(contest):
    parts = [f"ℹ️ <b>{html.escape(contest.name)}</b>"]
    if contest.description:
        parts.append(html.escape(contest.description))
    if contest.ends_at:
        parts.append(f"⏳ Tugash vaqti: {timezone.localtime(contest.ends_at):%d.%m.%Y %H:%M}")
    return "\n\n".join(parts)


def start(user, chat_id, param):
    contest = Contest.active()
    if not contest:
        return send(chat_id, "Hozir faol konkurs yo'q.", REMOVE_KB)
    telegram_id = user.get("id")
    p, created = Participant.objects.get_or_create(
        contest=contest, telegram_id=telegram_id, defaults=_user_fields(user),
    )
    if created and param.startswith("r_"):
        referrer = Participant.objects.filter(contest=contest, pk=_int(param[2:])).first()
        if referrer and referrer.telegram_id != telegram_id:
            p.referred_by = referrer
            p.save(update_fields=["referred_by"])

    if p.state == Participant.State.DONE:
        return send(chat_id, "👋 Xush kelibsiz! Natijangiz, reyting va taklif havolangiz — pastdagi tugmalarda.\n"
                             "Savol bo'lsa, shu yerga yozing — admin javob beradi.", MENU_KB)

    if p.state == Participant.State.CONSENT:
        intro = contest.description or f"{contest.name} konkursiga xush kelibsiz!"
        # Kanal havolasi darhol — ro'yxatdan o'tmasa ham kanalga qo'shila oladi (taklif qilgan odamga sanaladi)
        channel_link = channel_link_for(p)
        keyboard = CONSENT_KB
        text = (f"{intro}\n\nKonkursda qatnashish uchun ma'lumotlaringiz (ism, familiya, telefon) "
                "kerakligiga rozilik bildiring.")
        if channel_link:
            keyboard = {"inline_keyboard": [
                [{"text": "📢 Kanalga qo'shilish", "url": channel_link, "style": "primary"}],
                *CONSENT_KB["inline_keyboard"],
            ]}
            text = f"{intro}\n\n👇 Avval kanalga qo'shiling.\n\n" + text.split("\n\n", 1)[1]
        return send(chat_id, text, keyboard)
    if p.state == Participant.State.NAME:
        return send(chat_id, "Ismingizni yozing.")
    return send(chat_id, "Telefon raqamingizni yuboring.", PHONE_KB)


def handle_callback(cq):
    answer_callback(cq.get("id"))
    chat_id = (cq.get("message") or {}).get("chat", {}).get("id")
    user = cq.get("from") or {}
    BotUser.touch(user)
    contest = Contest.active()
    p = Participant.objects.filter(contest=contest, telegram_id=user.get("id")).first() if contest else None
    if not p or chat_id is None:
        return
    decision = (cq.get("data") or "").split(":", 1)[-1]
    if p.state != Participant.State.CONSENT:
        return
    if decision == "yes":
        p.state = Participant.State.NAME
        p.consent_at = timezone.now()
        p.save(update_fields=["state", "consent_at"])
        return send(chat_id, "Rahmat! Ismingizni yozing.")
    send(chat_id, "Rozilik bermaganingiz uchun konkursda ishtirok etolmaysiz. Fikringiz o'zgarsa — /start.")


def complete(p, with_menu=False):
    """Reklama posti + tugmalar: "Kanalga qo'shilish" (taklif qilgan odamning kanal havolasi — referal shu
    orqali sanaladi) va "Do'stlarga yuborish" (shaxsiy referal havola bilan ulashish oynasi).

    with_menu: ro'yxatdan endi o'tganda postdan keyin menyu tugmalari bilan qisqa xabar ham yuboriladi
    (Telegram bitta xabarga ham post tugmalarini, ham menyu tugmalarini qo'yishga ruxsat bermaydi).
    """
    channel_link = channel_link_for(p)
    try:
        personal_link = p.personal_link
    except PublishError as exc:
        log.warning("Bot username olinmadi: %s", exc)
        personal_link = ""
    if not personal_link:
        return send(p.telegram_id, "Ro'yxatdan o'tdingiz! 🎉 Havolalar hozir tayyor emas — birozdan so'ng /start bosing.",
                    REMOVE_KB)
    show_typing(p.telegram_id)
    result = send(p.telegram_id, PROMO_POST.format(link=html.escape(personal_link, quote=True)),
                  promo_keyboard(personal_link, channel_link), as_html=True)
    if with_menu:
        send(p.telegram_id, "👇 Natijangiz, reyting va taklif havolangiz — pastdagi tugmalarda.\n"
                            "Savol bo'lsa, shu yerga yozing — admin javob beradi.", MENU_KB)
    return result


def channel_link_for(p):
    """Kanalga kirish havolasi: taklif qilgan odamniki (referal unga sanaladi), bo'lmasa o'zining havolasi."""
    try:
        return invite_link_for(p.referred_by or p)
    except PublishError as exc:
        log.warning("Kanal havolasi yaratilmadi (bot kanalda adminmi?): %s", exc)
        return ""


def promo_keyboard(personal_link, channel_link=""):
    # style: "success" — yashil tugma (Telegram 2026-fevraldan keyingi ilovalarda; eskilarida oddiy rangda chiqadi)
    share_url = f"https://t.me/share/url?url={quote(personal_link, safe='')}&text={quote(SHARE_TEXT, safe='')}"
    rows = []
    if channel_link:
        rows.append([{"text": "📢 Kanalga qo'shilish", "url": channel_link, "style": "primary"}])
    rows.append([{"text": "📤 Do'stlarga yuborish", "url": share_url, "style": "success"}])
    return {"inline_keyboard": rows}


def handle_chat_member(cm):
    member = cm.get("new_chat_member") or {}
    old_status, new_status = (cm.get("old_chat_member") or {}).get("status"), member.get("status")
    user = member.get("user") or {}
    if new_status in LEFT and old_status in JOINED:
        # Chiqish xabarida Telegram taklif havolasini yubormaydi — referalni odamning ID si bo'yicha topamiz
        return handle_left(user)
    link = (cm.get("invite_link") or {}).get("invite_link")
    if not link:
        return  # faqat taklif havolasi orqali qo'shilganlar hisobga olinadi
    referrer = Participant.objects.filter(invite_link=link).select_related("contest").first()
    if not referrer:
        return
    if (cm.get("chat") or {}).get("id") is None:
        return
    if user.get("id") == referrer.telegram_id:
        return  # o'zini o'zi taklif qilish

    if new_status in JOINED and old_status in LEFT + (None,):
        name = " ".join(p for p in (user.get("first_name"), user.get("last_name")) if p) or str(user.get("id"))
        ref, created = Referral.objects.get_or_create(
            contest=referrer.contest, joined_telegram_id=user.get("id"),
            defaults={"referrer": referrer, "joined_name": name[:200]},
        )
        if not created and not ref.is_active and ref.referrer_id == referrer.pk:
            ref.is_active, ref.left_at = True, None  # chiqib, yana shu havola orqali qaytdi
            ref.save(update_fields=["is_active", "left_at"])
            created = True
        if created:
            count = referral_count(referrer)
            send(referrer.telegram_id, f"🎉 {name} kanalga qo'shildi!\nSizning hisobingiz: {count} ta odam.", MENU_KB)


def handle_left(user):
    """Kanaldan chiqqan odam — uni taklif qilganlarning hisobi kamayadi va ularga xabar boradi."""
    refs = Referral.objects.filter(joined_telegram_id=user.get("id"), is_active=True).select_related("referrer")
    for ref in refs:
        ref.is_active, ref.left_at = False, timezone.now()
        ref.save(update_fields=["is_active", "left_at"])
        name = ref.joined_name or " ".join(
            p for p in (user.get("first_name"), user.get("last_name")) if p) or str(user.get("id"))
        send(ref.referrer.telegram_id,
             f"😔 {name} kanaldan chiqdi.\nSizning hisobingiz: {referral_count(ref.referrer)} ta odam.", MENU_KB)


def _int(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


# --------------------------------------------------------------------------- #
#  Webhook
# --------------------------------------------------------------------------- #
@csrf_exempt
def webhook(request):
    secret = settings.TELEGRAM_WEBHOOK_SECRET
    if not secret:
        return HttpResponseNotFound()
    if request.method != "POST":
        return HttpResponseNotAllowed(["POST"])
    if request.headers.get("X-Telegram-Bot-Api-Secret-Token", "") != secret:
        log.warning("Webhook: secret mos kelmadi — so'rov rad etildi")
        return HttpResponse(status=403)
    try:
        update = json.loads(request.body or b"{}")
    except ValueError:
        log.warning("Webhook: JSON noto'g'ri")
        return HttpResponse("ok")
    log.info("Webhook: yangilanish keldi (%s)", ", ".join(update.keys()) or "bo'sh")
    try:
        handle_update(update)
    except Exception:  # Telegram xatoga qayta-qayta urinmasligi uchun doim 200
        log.exception("Bot yangilanishini qayta ishlashda xatolik")
    return HttpResponse("ok")
