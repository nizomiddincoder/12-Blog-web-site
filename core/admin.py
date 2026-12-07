from django import forms
from django.contrib import admin
from django.db.models import Count, Max, Q
from django.shortcuts import redirect
from django.urls import reverse
from django.utils.html import format_html, format_html_join

from .contest_models import Contest, Participant, Referral
from .favicons import favicon_img, host_of
from .media_utils import MEDIA_EXTENSIONS, extension
from .models import (
    FAQ,
    Company,
    Experience,
    Post,
    PostMedia,
    Project,
    ProjectMedia,
    Service,
    SiteSettings,
    Stat,
    Testimonial,
)


# --------------------------------------------------------------------------- #
#  Bir vaqtda bir nechta fayl yuklash maydoni
# --------------------------------------------------------------------------- #
class MultipleFileInput(forms.ClearableFileInput):
    allow_multiple_selected = True


class MultipleFileField(forms.FileField):
    def __init__(self, *args, **kwargs):
        kwargs.setdefault(
            "widget", MultipleFileInput(attrs={"accept": ",".join("." + e for e in MEDIA_EXTENSIONS)})
        )
        super().__init__(*args, **kwargs)

    def clean(self, data, initial=None):
        single = super().clean
        if isinstance(data, (list, tuple)):
            files = [single(d, initial) for d in data if d]
        else:
            files = [single(data, initial)] if data else []
        bad = [f.name for f in files if extension(f.name) not in MEDIA_EXTENSIONS]
        if bad:
            raise forms.ValidationError(
                "Ruxsat etilmagan fayl turi: %(files)s. Ruxsat etilgan: %(ext)s",
                params={"files": ", ".join(bad), "ext": ", ".join(MEDIA_EXTENSIONS)},
            )
        return files


def media_preview(obj, size=90):
    if not obj or not obj.file:
        return "—"
    url = obj.file.url
    if obj.is_video:
        return format_html(
            '<video src="{}#t=0.1" style="height:{}px;border-radius:6px" muted preload="metadata"></video>', url, size
        )
    return format_html(
        '<a href="{}" target="_blank"><img src="{}" style="height:{}px;border-radius:6px;object-fit:cover"></a>',
        url, url, size,
    )


class MediaInlineBase(admin.TabularInline):
    extra = 0
    fields = ("preview", "file", "caption", "order", "info")
    readonly_fields = ("preview", "info")

    @admin.display(description="Ko'rinish")
    def preview(self, obj):
        return media_preview(obj) if obj and obj.pk else "—"

    @admin.display(description="Ma'lumot")
    def info(self, obj):
        if not obj or not obj.pk:
            return "—"
        parts = [obj.get_kind_display()]
        if obj.width and obj.height:
            parts.append(f"{obj.width}×{obj.height}")
        try:
            parts.append(f"{obj.file.size / 1024 / 1024:.1f} MB")
        except OSError:
            parts.append("fayl topilmadi")
        return " · ".join(parts)


class MediaUploadAdminMixin:
    """Formadagi 'new_media' maydonidan kelgan fayllarni media yozuvlariga aylantiradi."""

    media_model = None
    media_fk = None

    def save_related(self, request, form, formsets, change):
        super().save_related(request, form, formsets, change)
        files = form.cleaned_data.get("new_media") or []
        if files:
            obj = form.instance
            start = obj.media.aggregate(m=Max("order"))["m"] or 0
            for i, f in enumerate(files, start=1):
                self.media_model.objects.create(**{self.media_fk: obj}, file=f, order=start + i)


# --------------------------------------------------------------------------- #
#  Sayt sozlamalari (yagona sahifa)
# --------------------------------------------------------------------------- #
@admin.register(SiteSettings)
class SiteSettingsAdmin(admin.ModelAdmin):
    fieldsets = (
        ("Bosh qism (hero)", {"fields": (
            "full_name", "hero_badge", "hero_title", "short_bio", "hero_video", "hero_video_poster",
        )}),
        ("Men haqimda", {"fields": ("avatar", "headline", "about", "location", "resume")}),
        ("Aloqa", {"fields": ("email", "phone")}),
        ("Ijtimoiy tarmoqlar (saytdagi havolalar)", {"fields": (
            "telegram_url", "telegram_channel_url", "instagram_url", "linkedin_url",
            "github_url", "youtube_url", "facebook_url", "x_url",
        )}),
        ("Pastki qism va SEO", {"fields": ("cta_title", "cta_text", "footer_text", "meta_description")}),
    )

    def has_add_permission(self, request):
        return not SiteSettings.objects.exists()

    def has_delete_permission(self, request, obj=None):
        return False

    def changelist_view(self, request, extra_context=None):
        obj = SiteSettings.load()
        return redirect(reverse("admin:core_sitesettings_change", args=[obj.pk]))


# --------------------------------------------------------------------------- #
#  Oddiy bo'limlar
# --------------------------------------------------------------------------- #
@admin.register(Stat)
class StatAdmin(admin.ModelAdmin):
    list_display = ("value", "label", "order")
    list_editable = ("order",)


@admin.register(Service)
class ServiceAdmin(admin.ModelAdmin):
    list_display = ("title", "is_visible", "order")
    list_editable = ("is_visible", "order")


@admin.register(FAQ)
class FAQAdmin(admin.ModelAdmin):
    list_display = ("question", "is_visible", "order")
    list_editable = ("is_visible", "order")


@admin.register(Experience)
class ExperienceAdmin(admin.ModelAdmin):
    list_display = ("role", "company", "period", "is_visible", "order")
    list_editable = ("is_visible", "order")


@admin.register(Company)
class CompanyAdmin(admin.ModelAdmin):
    list_display = ("logo_preview", "name", "website_link", "is_visible", "order")
    list_display_links = ("logo_preview", "name")
    list_editable = ("is_visible", "order")
    search_fields = ("name",)

    @admin.display(description="Logo")
    def logo_preview(self, obj):
        if obj.logo:
            return format_html('<img src="{}" style="height:36px;max-width:90px;object-fit:contain">', obj.logo.url)
        return favicon_img(obj.website, 28) or "—"

    @admin.display(description="Sayti", ordering="website")
    def website_link(self, obj):
        if not obj.website:
            return "—"
        return format_html(
            '<a class="ds-link-fav" href="{}" target="_blank" rel="noopener">{}{}</a>',
            obj.website, favicon_img(obj.website, 16), host_of(obj.website),
        )


@admin.register(Testimonial)
class TestimonialAdmin(admin.ModelAdmin):
    list_display = ("author", "position", "is_visible", "order")
    list_editable = ("is_visible", "order")


# --------------------------------------------------------------------------- #
#  Loyihalar
# --------------------------------------------------------------------------- #
class ProjectMediaInline(MediaInlineBase):
    model = ProjectMedia


class ProjectAdminForm(forms.ModelForm):
    new_media = MultipleFileField(
        label="Galereyaga rasm/video qo'shish", required=False,
        help_text="Bir vaqtda bir nechta fayl tanlash mumkin. Fayllar asl sifatida saqlanadi.",
    )

    class Meta:
        model = Project
        fields = "__all__"


@admin.register(Project)
class ProjectAdmin(MediaUploadAdminMixin, admin.ModelAdmin):
    form = ProjectAdminForm
    media_model = ProjectMedia
    media_fk = "project"
    inlines = [ProjectMediaInline]
    list_display = ("cover_preview", "title", "client", "year", "is_featured", "is_visible", "order")
    list_display_links = ("cover_preview", "title")
    list_editable = ("is_featured", "is_visible", "order")
    search_fields = ("title", "summary", "client", "tags")
    fieldsets = (
        (None, {"fields": ("title", "summary", "description", "cover", "new_media")}),
        ("Ma'lumotlar", {"fields": ("client", "year", "tags", "url")}),
        ("Ko'rinish", {"fields": ("is_featured", "is_visible", "order", "slug")}),
    )

    @admin.display(description="Muqova")
    def cover_preview(self, obj):
        if obj.cover:
            return format_html('<img src="{}" style="height:40px;border-radius:4px">', obj.cover.url)
        return "—"


# --------------------------------------------------------------------------- #
#  Postlar (faqat saytda e'lon qilinadi)
# --------------------------------------------------------------------------- #
class PostMediaInline(MediaInlineBase):
    model = PostMedia


class PostAdminForm(forms.ModelForm):
    new_media = MultipleFileField(
        label="Rasm / video qo'shish", required=False,
        help_text=(
            "Bir vaqtda bir nechta fayl tanlash mumkin (jpg, png, webp, gif, mp4, mov, webm). "
            "Fayllar hech qanday siqilmasdan, asl sifatida saqlanadi."
        ),
    )

    class Meta:
        model = Post
        fields = "__all__"


@admin.register(Post)
class PostAdmin(MediaUploadAdminMixin, admin.ModelAdmin):
    form = PostAdminForm
    media_model = PostMedia
    media_fk = "post"
    inlines = [PostMediaInline]
    list_display = ("title", "site_state", "published_at", "media_count")
    list_filter = ("is_published", "published_at")
    search_fields = ("title", "content")
    date_hierarchy = "published_at"
    fieldsets = (
        (None, {"fields": ("title", "content", "new_media")}),
        ("E'lon qilish", {
            "fields": ("is_published", "published_at"),
            "description": "Post faqat shu saytda chiqadi. Kelajakdagi vaqt qo'ysangiz, o'sha vaqtda chiqadi.",
        }),
        ("Qo'shimcha", {"fields": ("slug",), "classes": ("collapse",)}),
    )

    def get_queryset(self, request):
        return super().get_queryset(request).annotate(_media_count=Count("media", distinct=True))

    @admin.display(description="Media", ordering="_media_count")
    def media_count(self, obj):
        return obj._media_count

    @admin.display(description="Saytda", ordering="is_published")
    def site_state(self, obj):
        if not obj.is_published:
            tone, label = "muted", "Qoralama"
        elif not obj.is_live:
            tone, label = "process", "Rejada"
        else:
            tone, label = "success", "E'lon qilingan"
        return format_html('<span class="ds-pill ds-pill--{}">{}</span>', tone, label)

# --------------------------------------------------------------------------- #
#  Telegram konkursi: konkurslar, ishtirokchilar, referallar
# --------------------------------------------------------------------------- #
def _active_referrals(**extra):
    return Count("referrals", filter=Q(referrals__is_active=True, **extra), distinct=True)


@admin.register(Contest)
class ContestAdmin(admin.ModelAdmin):
    list_display = ("name", "is_active", "participants_count", "referrals_count", "starts_at", "ends_at")
    list_editable = ("is_active",)
    readonly_fields = ("leaderboard",)
    fieldsets = (
        (None, {"fields": ("name", "is_active", "starts_at", "ends_at")}),
        ("Kanal va matn", {"fields": ("channel_id", "description")}),
        ("Natijalar", {"fields": ("leaderboard",)}),
    )

    def get_queryset(self, request):
        return super().get_queryset(request).annotate(
            _participants=Count("participants", distinct=True),
            _referrals=_active_referrals(),
        )

    @admin.display(description="Ishtirokchilar", ordering="_participants")
    def participants_count(self, obj):
        return obj._participants

    @admin.display(description="Referallar (kanalda)", ordering="_referrals")
    def referrals_count(self, obj):
        return obj._referrals

    @admin.display(description="Yetakchilar (top 10)")
    def leaderboard(self, obj):
        if not obj.pk:
            return "—"
        top = (
            Participant.objects.filter(contest=obj)
            .annotate(n=_active_referrals())
            .filter(n__gt=0).order_by("-n", "created_at")[:10]
        )
        rows = format_html_join(
            "", "<tr><td>{}</td><td>{}</td><td>{}</td><td><b>{}</b></td></tr>",
            ((i, p.full_name or p.username or p.telegram_id, p.phone or "—", p.n)
             for i, p in enumerate(top, start=1)),
        )
        if not rows:
            return "Hali referallar yo'q."
        return format_html(
            '<table class="ds-table"><thead><tr><th>#</th><th>Ism</th><th>Telefon</th><th>Taklif</th></tr>'
            "</thead><tbody>{}</tbody></table>", rows,
        )


@admin.register(Participant)
class ParticipantAdmin(admin.ModelAdmin):
    list_display = ("display_name", "username", "phone", "contest", "state", "referred_by",
                    "referrals_count", "created_at")
    list_select_related = ("contest", "referred_by")
    list_filter = ("contest", "state")
    search_fields = ("first_name", "last_name", "username", "phone")
    readonly_fields = ("telegram_id", "username", "first_name", "last_name", "phone", "state",
                       "referred_by", "invite_link", "consent_at", "created_at")
    fields = readonly_fields

    def get_queryset(self, request):
        return super().get_queryset(request).annotate(_refs=_active_referrals())

    @admin.display(description="Ism familiya", ordering="first_name")
    def display_name(self, obj):
        return obj.full_name or "—"

    @admin.display(description="Taklif qilgan odamlar", ordering="_refs")
    def referrals_count(self, obj):
        return obj._refs

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False  # faqat ko'rish va o'chirish (shaxsiy ma'lumot so'ralganda)


@admin.register(Referral)
class ReferralAdmin(admin.ModelAdmin):
    list_display = ("joined_name", "joined_telegram_id", "referrer", "contest", "is_active", "joined_at", "left_at")
    list_select_related = ("referrer", "contest")
    list_filter = ("contest", "is_active")
    search_fields = ("joined_name", "referrer__first_name", "referrer__last_name")
    readonly_fields = ("contest", "referrer", "joined_telegram_id", "joined_name", "joined_at", "is_active", "left_at")
    fields = readonly_fields

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False
