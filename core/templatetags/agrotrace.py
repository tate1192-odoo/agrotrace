from django import template
from django.utils.formats import number_format

from ..models import unit_label

register = template.Library()


def _format_number(value, decimals):
    if value is None or value == "":
        return ""
    try:
        places = max(0, int(decimals))
    except (TypeError, ValueError):
        places = 2
    return number_format(value, decimal_pos=places, use_l10n=True, force_grouping=True)


@register.filter
def tr_num(value, decimals="2"):
    """Turkish-localised number with grouped thousands and fixed decimals."""
    return _format_number(value, decimals)


@register.filter
def money(value, decimals="2"):
    """Turkish-lira amount, with a dash for missing values."""
    formatted = _format_number(value, decimals)
    return f"{formatted} TL" if formatted else "—"


@register.filter
def unit_symbol(value):
    """Canonical display symbol for a stored input unit code."""
    return unit_label(value)
