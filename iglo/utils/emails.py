from typing import Any

from django.conf import settings
from django.core.mail import EmailMessage
from django.template.loader import get_template


LEGACY_PROD_DOMAINS = {"iglo.szalenisamuraje.org"}


def get_email_base_url() -> str:
    explicit = getattr(settings, "EMAIL_BASE_URL", None)
    if explicit:
        return explicit.rstrip("/")
    domain = (getattr(settings, "DOMAIN", "") or "").strip()
    if not domain or domain in LEGACY_PROD_DOMAINS:
        return getattr(settings, "BASE_URL", "https://iglo.go.art.pl").rstrip("/")
    if domain.startswith(("http://", "https://")):
        return domain.rstrip("/")
    return f"https://{domain}"


def send_email(
        subject_template: str,
        body_template: str,
        context: dict[str, Any],
        to: list[str],
        **kwargs,
):
    context = context | {"domain": get_email_base_url()}
    subject = get_template(subject_template).render(context).strip()
    body = get_template(body_template).render(context)
    msg = EmailMessage(subject=subject, body=body, to=to, **kwargs)
    msg.content_subtype = "html"
    msg.send()
