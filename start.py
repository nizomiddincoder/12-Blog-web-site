"""Serverda (Railway) ishga tushirish: migratsiya → static → admin (birinchi marta) → gunicorn."""
import os
import subprocess
import sys

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")


def manage(*args):
    subprocess.run([sys.executable, "manage.py", *args], check=True)


def check_storage():
    """Baza qayerda saqlanayotganini logga yozadi; Railway'da Volume bo'lmasa baland ogohlantiradi."""
    volume = os.getenv("RAILWAY_VOLUME_MOUNT_PATH", "").strip()
    data_dir = volume or os.getenv("DATA_DIR", "").strip().strip("<>").strip()
    if data_dir:
        os.makedirs(os.path.join(data_dir, "media"), exist_ok=True)
    print(f"Ma'lumotlar papkasi: {data_dir or '(loyiha papkasi)'}", flush=True)
    if os.getenv("RAILWAY_ENVIRONMENT") and not volume:
        print(
            "\n" + "!" * 70 + "\n"
            "DIQQAT: Railway Volume ulanmagan! Baza va yuklangan fayllar vaqtinchalik diskda —\n"
            "keyingi deployda HAMMASI O'CHIB KETADI. Railway → xizmat → Attach Volume → Mount path: /data\n"
            + "!" * 70 + "\n",
            flush=True,
        )


def main():
    check_storage()

    manage("migrate", "--noinput")
    manage("collectstatic", "--noinput", "--verbosity", "0")

    # Birinchi admin: DJANGO_SUPERUSER_USERNAME / _PASSWORD / _EMAIL berilgan bo'lsa va hali yo'q bo'lsa.
    if os.getenv("DJANGO_SUPERUSER_USERNAME") and os.getenv("DJANGO_SUPERUSER_PASSWORD"):
        import django

        django.setup()
        from django.contrib.auth import get_user_model

        if not get_user_model().objects.filter(username=os.environ["DJANGO_SUPERUSER_USERNAME"]).exists():
            manage("createsuperuser", "--noinput")

    # Telegram bot webhook'i: har deployda serverning o'z SITE_URL va TELEGRAM_WEBHOOK_SECRET qiymatlari bilan
    # qayta o'rnatiladi — qo'lda ishga tushirish va lokal/server sozlamalari farqi tufayli bot jim qolmaydi.
    if os.getenv("TELEGRAM_BOT_TOKEN") and os.getenv("TELEGRAM_WEBHOOK_SECRET"):
        result = subprocess.run([sys.executable, "manage.py", "telegram_webhook"])
        if result.returncode != 0:
            print("OGOHLANTIRISH: Telegram webhook o'rnatilmadi — yuqoridagi xatoni ko'ring.", flush=True)

    os.execvp(sys.executable, [
        sys.executable, "-m", "gunicorn", "config.wsgi:application",
        "-c", os.path.join(os.path.dirname(os.path.abspath(__file__)), "gunicorn.conf.py"),
    ])


if __name__ == "__main__":
    main()
