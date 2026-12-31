from django import template

register = template.Library()


@register.filter
def usd(value):
    return "" if value is None else f"{'−' if value < 0 else ''}${abs(value):,.2f}"


@register.filter
def signed_usd(value):
    if value == 0:
        return "$0.00"
    return f"{'−' if value < 0 else '+'}${abs(value):,.2f}"


@register.filter
def signed_pct(value):
    if round(value, 2) == 0:
        return "0.00%"
    return f"{'−' if value < 0 else '+'}{abs(value):.2f}%"


@register.filter
def direction(value):
    return "down" if value < 0 else "up"
