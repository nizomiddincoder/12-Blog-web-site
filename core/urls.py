from django.urls import path

from . import telegram_contest, views

urlpatterns = [
    path("telegram/webhook/", telegram_contest.webhook, name="telegram_webhook"),
    path("", views.home, name="home"),
    path("blog/", views.post_list, name="post_list"),
    path("blog/<slug:slug>/", views.post_detail, name="post_detail"),
    path("ishlar/", views.project_list, name="project_list"),
    path("ishlar/<slug:slug>/", views.project_detail, name="project_detail"),
    path("robots.txt", views.robots_txt, name="robots_txt"),
    path("maxfiylik/", views.privacy, name="privacy"),
]
