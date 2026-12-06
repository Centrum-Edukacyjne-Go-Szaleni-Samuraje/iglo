import datetime
from typing import Optional
from zoneinfo import ZoneInfo

from django import template
from django.utils.html import format_html

register = template.Library()

WARSAW_TZ = ZoneInfo("Europe/Warsaw")


def _to_warsaw(dt: Optional[datetime.datetime]) -> Optional[datetime.datetime]:
    if not dt or not isinstance(dt, datetime.datetime):
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=WARSAW_TZ)
    return dt.astimezone(WARSAW_TZ)


@register.filter
def warsaw_tz(dt: Optional[datetime.datetime]) -> str:
    aware = _to_warsaw(dt)
    if not aware:
        return "CET"
    return aware.tzname() or "CET"


@register.filter
def warsaw_datetime(dt: Optional[datetime.datetime]) -> str:
    aware = _to_warsaw(dt)
    if not aware:
        return ""
    tz_label = aware.tzname() or "CET"
    return f"{aware.strftime('%d/%m/%Y %H:%M')} {tz_label}"


@register.filter
def warsaw_iso(dt: Optional[datetime.datetime]) -> str:
    aware = _to_warsaw(dt)
    if not aware:
        return ""
    return aware.isoformat()


@register.simple_tag
def local_datetime(dt: Optional[datetime.datetime]) -> str:
    aware = _to_warsaw(dt)
    if not aware:
        return ""
    tz_label = aware.tzname() or "CET"
    warsaw_str = f"{aware.strftime('%d/%m/%Y %H:%M')} {tz_label}"
    return format_html(
        '<time class="js-local-datetime" datetime="{}" data-warsaw="{}" title="Europe/Warsaw: {}">{}</time>',
        aware.isoformat(),
        warsaw_str,
        warsaw_str,
        warsaw_str,
    )
