"""Admin panel dizayni uchun teglar: favicon'lar va bosh sahifa (dashboard) ma'lumotlari."""
from django import template
from django.utils import timezone

from ..favicons import favicon_img, favicon_src
from ..models import Company, Post, Project, SiteSettings

register = template.Library()


@register.simple_tag
def favicon(target, size=18, css_class=""):
    return favicon_img(target, size, css_class)


# Yon menyu guruhlari: (kalit, sarlavha, ikonka, model object_name lari tartibi bilan)
NAV_GROUPS = [
    ("content", "Kontent", "bi-journal-richtext",
     ["Post", "Project", "Experience", "Service", "Testimonial", "FAQ", "Stat", "Company"]),
    ("contest", "Telegram konkurs", "bi-trophy", ["Contest", "Participant", "Referral"]),
    ("bot", "Telegram bot", "bi-robot", ["InboxMessage", "Broadcast", "BotUser"]),
    ("site", "Sayt", "bi-sliders", ["SiteSettings"]),
    ("users", "Foydalanuvchilar", "bi-people-fill", ["User", "Group"]),
]
NAV_ICONS = {
    "Post": "bi-newspaper", "Project": "bi-briefcase", "Experience": "bi-person-workspace",
    "Service": "bi-grid", "Testimonial": "bi-chat-quote", "FAQ": "bi-question-circle",
    "Stat": "bi-123", "Company": "bi-building", "Contest": "bi-trophy", "Participant": "bi-people",
    "Referral": "bi-diagram-3", "SiteSettings": "bi-gear", "User": "bi-person", "Group": "bi-shield",
    "InboxMessage": "bi-chat-dots", "Broadcast": "bi-megaphone", "BotUser": "bi-person-lines-fill",
}
# Yon menyuda qisqa yorliqlar (to'liq nomlar sahifa sarlavhalarida qoladi)
NAV_LABELS = {
    "Post": "Postlar", "Project": "Loyihalar", "Experience": "Tajriba", "Service": "Xizmatlar",
    "Testimonial": "Fikr-mulohazalar", "FAQ": "Savol-javoblar", "Stat": "Raqamlar", "Company": "Hamkor kompaniyalar",
    "Contest": "Konkurslar", "Participant": "Ishtirokchilar", "Referral": "Referallar",
    "SiteSettings": "Sayt sozlamalari", "User": "Foydalanuvchilar", "Group": "Guruhlar",
    "InboxMessage": "Kelgan xabarlar", "Broadcast": "Rassilka", "BotUser": "Obunachilar",
}
NAV_FAVICONS = {
    "Contest": ["telegram"], "Participant": ["telegram"], "Referral": ["telegram"],
    "InboxMessage": ["telegram"], "Broadcast": ["telegram"], "BotUser": ["telegram"],
}


@register.simple_tag(takes_context=True)
def admin_nav(context):
    """Admin yon menyusi: modellarni mavzu bo'yicha guruhlaydi. Ro'yxatga kirmaganlari 'Boshqa'ga tushadi."""
    request = context["request"]
    models = {
        m["object_name"]: m
        for app in context.get("available_apps") or []
        for m in app["models"] if m.get("admin_url")
    }
    groups, used = [], set()
    for key, title, icon, names in NAV_GROUPS:
        items = []
        for name in names:
            model = models.get(name)
            if not model:
                continue
            used.add(name)
            items.append(_nav_item(model, name, request.path))
        if items:
            groups.append(_nav_group(key, title, icon, items))
    rest = [_nav_item(m, n, request.path) for n, m in models.items() if n not in used]
    if rest:
        groups.append(_nav_group("other", "Boshqa", "bi-three-dots", rest))
    return groups


def _nav_item(model, name, path):
    return {
        "name": NAV_LABELS.get(name, model["name"]),
        "url": model["admin_url"],
        "icon": NAV_ICONS.get(name, "bi-circle"),
        "active": path.startswith(model["admin_url"]),
        "favicons": NAV_FAVICONS.get(name, []),
    }


def _nav_group(key, title, icon, items):
    return {
        "key": key, "title": title, "icon": icon, "items": items,
        "active": any(item["active"] for item in items),
    }


@register.simple_tag
def site_settings():
    """SiteSettings — `site` nomi login sahifasida Django tomonidan band qilingani uchun alohida teg."""
    return SiteSettings.load()


@register.simple_tag
def site_favicon(initials):
    """Sayt va admin tab uchun favicon: qora fonda oq bosh harflar (data URI)."""
    letters = "".join(ch for ch in (initials or "?") if ch.isalnum())[:2] or "?"
    svg = (
        "<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 64 64'>"
        "<rect width='64' height='64' rx='16' fill='%230b0b0b'/>"
        "<text x='32' y='42' text-anchor='middle' font-family='Arial,sans-serif' "
        f"font-size='28' font-weight='700' fill='%23ffffff'>{letters}</text></svg>"
    )
    return "data:image/svg+xml," + svg.replace("<", "%3C").replace(">", "%3E").replace(" ", "%20")


@register.filter
def favicon_url(target):
    return favicon_src(target)


def post_state(post):
    """Postning holati: (matn, rang) — jadvaldagi pill uchun."""
    if not post.is_published:
        return "Qoralama", "muted"
    if post.published_at > timezone.now():
        return "Rejada", "process"
    return "Saytda", "success"


@register.simple_tag(takes_context=True)
def admin_dashboard(context):
    now = timezone.now()
    posts = Post.objects.all()
    projects = Project.objects.all()

    recent_posts = []
    for post in Post.objects.prefetch_related("media")[:5]:
        label, state_tone = post_state(post)
        recent_posts.append({"post": post, "cover": post.cover, "state": label, "tone": state_tone})

    company_sites = list(
        Company.objects.exclude(website="").values_list("website", flat=True)[:3]
    )

    return {
        "posts_total": posts.count(),
        "posts_live": posts.filter(is_published=True, published_at__lte=now).count(),
        "posts_scheduled": posts.filter(is_published=True, published_at__gt=now).count(),
        "last_post": posts.order_by("-published_at").first(),
        "projects_total": projects.count(),
        "projects_visible": projects.filter(is_visible=True).count(),
        "projects_featured": projects.filter(is_featured=True).count(),
        "last_project": projects.order_by("-created_at").first(),
        "company_sites": company_sites,
        "recent_posts": recent_posts,
    }
