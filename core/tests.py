import json
import os
from datetime import timedelta
from unittest import mock

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from core.models import Post


class FakeResponse:
    def __init__(self, result=None, status=200, headers=None, payload=None):
        self.status_code = status
        self.headers = headers or {}
        self._payload = payload if payload is not None else {"ok": True, "result": result}
        self.text = json.dumps(self._payload)

    def json(self):
        return self._payload


class FakeBot:
    """Telegram Bot API o'rnini bosadi: metod nomiga qarab javob beradi."""

    def __init__(self):
        self.sent, self.links, self.methods = [], 0, []

    def __call__(self, url, data=None, files=None, timeout=None):
        method = url.rsplit("/", 1)[1]
        self.methods.append(method)
        if method == "getMe":
            return FakeResponse({"username": "testbot"})
        if method == "createChatInviteLink":
            self.links += 1
            return FakeResponse({"invite_link": f"https://t.me/+link{self.links}"})
        if method == "sendMessage":
            self.sent.append(data)
            return FakeResponse({"message_id": 1})
        return FakeResponse(True)


@override_settings(TELEGRAM_BOT_TOKEN="1:T", TELEGRAM_CHANNEL_ID="@kanal", TELEGRAM_WEBHOOK_SECRET="hook-secret")
class ContestBotTests(TestCase):
    def setUp(self):
        from core import telegram_contest
        from core.contest_models import Contest

        telegram_contest._username_cache.clear()
        self.bot = FakeBot()
        self.contest = Contest.objects.create(name="Test konkurs", is_active=True, description="Maqsad matni")
        self.patch = mock.patch("core.telegram_api.requests.post", side_effect=self.bot)
        self.patch.start()
        self.sleep = mock.patch("core.telegram_contest.time.sleep")  # "yozmoqda..." pauzasi testni sekinlashtirmasin
        self.sleep.start()

    def tearDown(self):
        self.patch.stop()
        self.sleep.stop()

    def update(self, payload, secret="hook-secret"):
        return self.client.post("/telegram/webhook/", data=json.dumps(payload), content_type="application/json",
                                HTTP_X_TELEGRAM_BOT_API_SECRET_TOKEN=secret)

    def text(self, uid, text):
        return {"update_id": 1, "message": {"message_id": 1, "chat": {"id": uid, "type": "private"},
                                            "from": {"id": uid, "first_name": "U", "username": f"u{uid}"},
                                            "text": text}}

    def contact(self, uid, phone):
        return {"update_id": 1, "message": {"message_id": 2, "chat": {"id": uid, "type": "private"},
                                            "from": {"id": uid, "first_name": "U"},
                                            "contact": {"phone_number": phone, "user_id": uid}}}

    def click(self, uid, data):
        return {"update_id": 1, "callback_query": {"id": "cb", "from": {"id": uid},
                                                   "message": {"chat": {"id": uid, "type": "private"}},
                                                   "data": data}}

    def register(self, uid, first, last, phone):
        self.update(self.text(uid, "/start"))
        self.update(self.click(uid, "consent:yes"))
        self.update(self.text(uid, f"{first} {last}"))
        self.update(self.contact(uid, phone))

    def join(self, referrer_link, new_uid, first="Vali", last="Valiyev"):
        return self.update({"update_id": 2, "chat_member": {
            "chat": {"id": -1001, "type": "channel"}, "from": {"id": 999},
            "old_chat_member": {"status": "left", "user": {"id": new_uid}},
            "new_chat_member": {"status": "member", "user": {"id": new_uid, "first_name": first, "last_name": last}},
            "invite_link": {"invite_link": referrer_link},
        }})

    def test_registration_collects_name_phone_and_gives_links(self):
        from core.contest_models import Participant

        self.update(self.text(1, "/start"))
        self.update(self.click(1, "consent:yes"))
        self.update(self.text(1, "Azizbek Karimov"))
        self.update(self.text(1, "salom"))  # telefon tugmasisiz
        self.update(self.contact(1, "+998 90 123 45 67"))
        p = Participant.objects.get()
        self.assertEqual((p.first_name, p.last_name, p.phone), ("Azizbek", "Karimov", "+998901234567"))
        self.assertEqual(p.state, Participant.State.DONE)
        # ro'yxatdan o'tgach: "yozmoqda..." → reklama posti (HTML) + tugmalar → menyu tugmalari bilan qisqa xabar
        promo, menu = self.bot.sent[-2], self.bot.sent[-1]
        self.assertEqual(self.bot.methods[-3:], ["sendChatAction", "sendMessage", "sendMessage"])
        self.assertIn("📊 Natijam", json.loads(menu["reply_markup"])["keyboard"][0][0]["text"])
        ref_link = f"https://t.me/testbot?start=r_{p.pk}"
        self.assertEqual(promo["parse_mode"], "HTML")
        self.assertIn(f'<a href="{ref_link}">', promo["text"])
        channel_btn, share_btn = [row[0] for row in json.loads(promo["reply_markup"])["inline_keyboard"]]
        self.assertEqual((channel_btn["text"], channel_btn["url"]), ("📢 Kanalga qo'shilish", "https://t.me/+link1"))
        self.assertEqual((share_btn["text"], share_btn["style"]), ("📤 Do'stlarga yuborish", "success"))
        self.assertTrue(share_btn["url"].startswith("https://t.me/share/url?url=https%3A%2F%2Ft.me%2Ftestbot%3Fstart%3Dr_"))

    def test_referral_is_counted_and_owner_is_notified(self):
        from core.contest_models import Participant, Referral

        self.register(1, "Azizbek", "Karimov", "+998901111111")
        owner = Participant.objects.get(telegram_id=1)
        self.update(self.text(2, f"/start r_{owner.pk}"))
        self.assertEqual(Participant.objects.get(telegram_id=2).referred_by, owner)
        self.update(self.click(2, "consent:yes"))
        self.update(self.text(2, "Vali Valiyev"))
        self.update(self.contact(2, "+998902222222"))
        self.assertIn("https://t.me/+link1", self.bot.sent[-2]["reply_markup"])  # do'st eganing kanal havolasi bilan kiradi

        self.bot.sent.clear()
        self.assertEqual(self.join("https://t.me/+link1", 2).status_code, 200)
        self.assertEqual(Referral.objects.filter(referrer=owner, is_active=True).count(), 1)
        notice = self.bot.sent[-1]
        self.assertEqual(notice["chat_id"], 1)
        self.assertIn("Vali Valiyev", notice["text"])
        self.assertIn("1 ta odam", notice["text"])

        # takroriy qo'shilish sanalmaydi va xabar yuborilmaydi
        self.bot.sent.clear()
        self.join("https://t.me/+link1", 2)
        self.assertEqual(Referral.objects.count(), 1)
        self.assertEqual(self.bot.sent, [])

        # chiqib ketish hisobni kamaytiradi
        self.update({"update_id": 3, "chat_member": {
            "chat": {"id": -1001, "type": "channel"}, "from": {"id": 999},
            "old_chat_member": {"status": "member", "user": {"id": 2}},
            "new_chat_member": {"status": "left", "user": {"id": 2}},
            "invite_link": {"invite_link": "https://t.me/+link1"},
        }})
        self.assertFalse(Referral.objects.get().is_active)

    def test_self_invite_and_foreign_links_are_ignored(self):
        from core.contest_models import Referral

        self.register(1, "Azizbek", "Karimov", "+998901111111")
        self.join("https://t.me/+link1", 1)  # o'zini o'zi taklif qilish
        self.join("https://t.me/+oddiy", 5)  # bizning havolamiz emas
        self.assertFalse(Referral.objects.exists())

    def test_new_active_contest_replaces_old(self):
        from core.contest_models import Contest

        new = Contest.objects.create(name="Yangi", is_active=True)
        self.contest.refresh_from_db()
        self.assertFalse(self.contest.is_active)
        self.assertEqual(Contest.active(), new)

    def test_any_name_text_is_accepted(self):
        from core.contest_models import Participant

        for uid, text, expected in ((1, "Azizbek", ("Azizbek", "")), (2, "AZ 123 🚀 pro", ("AZ", "123 🚀 pro"))):
            self.update(self.text(uid, "/start"))
            self.update(self.click(uid, "consent:yes"))
            self.update(self.text(uid, text))
            p = Participant.objects.get(telegram_id=uid)
            self.assertEqual((p.first_name, p.last_name, p.state), (*expected, Participant.State.PHONE))

    def test_start_gives_channel_link_immediately(self):
        from core.contest_models import Participant, Referral

        self.update(self.text(1, "/start"))
        rows = json.loads(self.bot.sent[-1]["reply_markup"])["inline_keyboard"]
        self.assertEqual((rows[0][0]["text"], rows[0][0]["url"]), ("📢 Kanalga qo'shilish", "https://t.me/+link1"))
        self.assertEqual(rows[1][0]["callback_data"], "consent:yes")  # rozilik tugmalari joyida

        # taklif qilingan do'st /start bosgan zahoti taklif qilganning havolasini oladi
        self.register(1, "Azizbek", "Karimov", "+998901111111")
        owner = Participant.objects.get(telegram_id=1)
        self.update(self.text(2, f"/start r_{owner.pk}"))
        self.assertIn("https://t.me/+link1", self.bot.sent[-1]["reply_markup"])
        # ro'yxatdan o'tmasdan kanalga kirsa ham taklif qilganga sanaladi
        self.join("https://t.me/+link1", 2)
        self.assertEqual(Referral.objects.filter(referrer=owner, is_active=True).count(), 1)

    def test_menu_buttons_and_inbox(self):
        from core.contest_models import BotUser, InboxMessage, Participant, Referral

        self.register(1, "Azizbek", "Karimov", "+998901111111")
        self.register(2, "Vali", "Valiyev", "+998902222222")
        owner = Participant.objects.get(telegram_id=1)
        Referral.objects.create(contest=self.contest, referrer=owner, joined_telegram_id=50, joined_name="Do'st")

        self.update(self.text(1, "📊 Natijam"))
        reply = self.bot.sent[-1]
        self.assertIn("<b>1</b> ta", reply["text"])
        self.assertIn("<b>1</b> / 2", reply["text"])
        self.assertIn("Natijam", reply["reply_markup"])  # doimiy menyu tugmalari

        self.update(self.text(2, "/reyting"))
        self.assertIn("🥇 Azizbek K. — 1 ta", self.bot.sent[-1]["text"])

        self.update(self.text(2, "Ochiq dars qachon?"))
        msg = InboxMessage.objects.get()
        self.assertEqual((msg.user.telegram_id, msg.text), (2, "Ochiq dars qachon?"))
        self.assertIn("adminga yetkazildi", self.bot.sent[-1]["text"])
        self.assertEqual(BotUser.objects.count(), 2)

    def test_leave_without_invite_link_updates_count(self):
        from core.contest_models import Participant, Referral

        self.register(1, "Azizbek", "Karimov", "+998901111111")
        self.join("https://t.me/+link1", 2)
        self.bot.sent.clear()
        # haqiqiy Telegram chiqish xabarida invite_link bo'lmaydi
        self.update({"update_id": 4, "chat_member": {
            "chat": {"id": -1001, "type": "channel"}, "from": {"id": 2},
            "old_chat_member": {"status": "member", "user": {"id": 2}},
            "new_chat_member": {"status": "left", "user": {"id": 2}},
        }})
        self.assertFalse(Referral.objects.get().is_active)
        self.assertIn("kanaldan chiqdi", self.bot.sent[-1]["text"])
        # yana shu havola orqali qaytsa — qayta sanaladi
        self.join("https://t.me/+link1", 2)
        self.assertEqual(Participant.objects.get(telegram_id=1).referrals.filter(is_active=True).count(), 1)

    def test_broadcast_reaches_active_users_only(self):
        from core.broadcast import start_broadcast
        from core.contest_models import BotUser, Broadcast

        BotUser.objects.create(telegram_id=10)
        BotUser.objects.create(telegram_id=11)
        BotUser.objects.create(telegram_id=12, is_blocked=True)
        b = Broadcast.objects.create(text="<b>Yangilik!</b>")
        with mock.patch("core.broadcast.time.sleep"):
            self.assertTrue(start_broadcast(b.pk, background=False))
            self.assertFalse(start_broadcast(b.pk, background=False))  # ikkinchi marta yuborilmaydi
        b.refresh_from_db()
        self.assertEqual((b.status, b.total, b.sent, b.failed), ("done", 2, 2, 0))
        self.assertEqual(sorted(m["chat_id"] for m in self.bot.sent), [10, 11])

    def test_webhook_rejects_wrong_secret(self):
        self.assertEqual(self.update(self.text(1, "/start"), secret="wrong").status_code, 403)
        self.assertEqual(self.bot.sent, [])

    @override_settings(TELEGRAM_WEBHOOK_SECRET="")
    def test_webhook_disabled_without_secret(self):
        self.assertEqual(self.client.post("/telegram/webhook/", data="{}", content_type="application/json").status_code, 404)


class CleanEnvTests(TestCase):
    def test_angle_brackets_are_stripped(self):
        from config.settings import clean_env

        with mock.patch.dict(os.environ, {"CLEAN_TEST": "  <boshqaruv-7x2/>  "}):
            self.assertEqual(clean_env("CLEAN_TEST"), "boshqaruv-7x2/")
        self.assertEqual(clean_env("CLEAN_TEST_MISSING", "x"), "x")


class AdminContestPagesTests(TestCase):
    def setUp(self):
        from core.contest_models import Contest, Participant, Referral

        self.admin = get_user_model().objects.create_superuser("boss2", "b2@example.com", "x-pass-123")
        self.client.force_login(self.admin)
        self.contest = Contest.objects.create(name="Admin konkurs", is_active=True)
        owner = Participant.objects.create(contest=self.contest, telegram_id=1, first_name="Azizbek",
                                           last_name="Karimov", phone="+998901111111", state="done")
        for i in range(3):
            Referral.objects.create(contest=self.contest, referrer=owner, joined_telegram_id=100 + i,
                                    joined_name=f"Do'st {i}")

    def test_sidebar_groups_render(self):
        response = self.client.get(reverse("admin:index"))
        self.assertContains(response, "Telegram konkurs")
        self.assertContains(response, 'data-section="contest"')
        self.assertNotContains(response, "Tarqatish va statistika")
        self.assertNotContains(response, "Ijtimoiy tarmoqlar")

    def test_contest_leaderboard_and_counts(self):
        response = self.client.get(reverse("admin:core_contest_change", args=[self.contest.pk]))
        self.assertContains(response, "Azizbek Karimov")
        self.assertContains(response, "<b>3</b>")
        response = self.client.get(reverse("admin:core_participant_changelist"))
        self.assertContains(response, "Azizbek")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.client.get(reverse("admin:core_referral_changelist")).status_code, 200)

    @override_settings(TELEGRAM_BOT_TOKEN="1:T")
    def test_inbox_reply_and_broadcast_pages(self):
        from core.contest_models import BotUser, InboxMessage

        user = BotUser.objects.create(telegram_id=77, first_name="Ali")
        msg = InboxMessage.objects.create(user=user, text="Salom, savolim bor")
        self.assertContains(self.client.get(reverse("admin:index")), "Kelgan xabarlar")
        self.assertContains(self.client.get(reverse("admin:core_inboxmessage_changelist")), "Javob kutmoqda")

        bot = FakeBot()
        with mock.patch("core.telegram_api.requests.post", side_effect=bot):
            response = self.client.post(reverse("admin:core_inboxmessage_change", args=[msg.pk]),
                                        {"reply_text": "Ertaga javob beramiz"})
        self.assertEqual(response.status_code, 302)
        msg.refresh_from_db()
        self.assertIsNotNone(msg.replied_at)
        self.assertEqual(bot.sent[-1]["chat_id"], 77)
        self.assertIn("Ertaga javob beramiz", bot.sent[-1]["text"])

        page = self.client.get(reverse("admin:core_broadcast_add"))
        self.assertContains(page, "<b>1</b> ta faol obunachiga")
        self.assertEqual(self.client.get(reverse("admin:core_botuser_changelist")).status_code, 200)


class PostAdminTests(TestCase):
    def setUp(self):
        self.admin = get_user_model().objects.create_superuser("boss3", "b3@example.com", "x-pass-123")
        self.client.force_login(self.admin)

    def test_post_add_form_has_no_social_fields(self):
        response = self.client.get(reverse("admin:core_post_add"))
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, "send_to_")

    def test_post_is_saved_on_site_only(self):
        response = self.client.post(reverse("admin:core_post_add"), {
            "title": "Yangilik", "content": "Matn", "is_published": "on",
            "published_at_0": "2020-01-01", "published_at_1": "10:00:00", "slug": "",
            "media-TOTAL_FORMS": "0", "media-INITIAL_FORMS": "0",
            "media-MIN_NUM_FORMS": "0", "media-MAX_NUM_FORMS": "1000",
        })
        self.assertEqual(response.status_code, 302)
        self.assertTrue(Post.objects.filter(title="Yangilik", is_published=True).exists())


class PageTests(TestCase):
    def test_pages_render(self):
        Post.objects.create(title="Salom dunyo", content="x")
        for url in ["/", "/blog/", "/blog/salom-dunyo/", "/ishlar/", "/robots.txt", "/sitemap.xml", "/maxfiylik/"]:
            self.assertEqual(self.client.get(url).status_code, 200, url)

    def test_cyrillic_slug(self):
        self.assertEqual(Post.objects.create(title="Янги ўқув йили").slug, "yangi-oquv-yili")

    def test_future_post_hidden(self):
        Post.objects.create(title="Kelajak", published_at=timezone.now() + timedelta(days=1))
        self.assertEqual(self.client.get("/blog/kelajak/").status_code, 404)

    def test_removed_connect_routes_are_gone(self):
        self.assertEqual(self.client.get("/connect/linkedin/").status_code, 404)
