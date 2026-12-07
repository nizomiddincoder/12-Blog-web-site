"""Gunicorn sozlamalari (Railway'da start.py ishga tushiradi).

Bitta worker jarayoni — Railway'da resurs tejash uchun. Fon rejalashtiruvchi yo'q:
postlar faqat saytda, e'lon vaqti kelganda ko'rinadi (qo'shimcha jarayon kerak emas).
"""
import os

bind = f"0.0.0.0:{os.getenv('PORT', '8000')}"
workers = 1
threads = 8
timeout = 120
accesslog = "-"
