"""Gunicorn sozlamalari (Railway'da start.py ishga tushiradi).

Bitta worker jarayoni: rejalashtirilgan postlar va statistika tekshiruvi shu jarayon ichidagi oqimda ishlaydi.
Alohida jarayon kerak emas — Railway'da xotira va hisoblash resursi tejaladi. workers > 1 bo'lsa,
har bir worker o'z rejalashtiruvchisini ishga tushirib, postlar ikki marta yuborilishi mumkin — shuning uchun 1.
"""
import os
import threading

bind = f"0.0.0.0:{os.getenv('PORT', '8000')}"
workers = 1
threads = 8
timeout = 900
accesslog = "-"


def _scheduler():
    import django

    django.setup()
    from django.core.management import call_command

    # Har 60 soniyada: vaqti kelgan postlar, navbatdagi yuborishlar va statistika (kerak bo'lsa)
    call_command("publish_scheduled", "--loop")


def post_worker_init(worker):
    threading.Thread(target=_scheduler, name="scheduler", daemon=True).start()
