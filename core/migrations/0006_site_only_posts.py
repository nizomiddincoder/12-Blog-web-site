from django.db import migrations


class Migration(migrations.Migration):
    """Postlar faqat saytda chiqadi: ijtimoiy tarmoqlarga yuborish, akkauntlar va statistika olib tashlanadi."""

    dependencies = [
        ("core", "0005_telegram_contest"),
    ]

    operations = [
        migrations.DeleteModel(name="PostDelivery"),
        migrations.DeleteModel(name="SocialAccount"),
        migrations.DeleteModel(name="PostStat"),
        migrations.DeleteModel(name="StatSnapshot"),
        migrations.RemoveField(model_name="post", name="send_to_telegram"),
        migrations.RemoveField(model_name="post", name="send_to_linkedin"),
        migrations.RemoveField(model_name="post", name="send_to_instagram"),
        migrations.RemoveField(model_name="sitesettings", name="telegram_media_mode"),
        migrations.RemoveField(model_name="sitesettings", name="add_site_link"),
    ]
