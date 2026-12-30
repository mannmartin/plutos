from decimal import Decimal

from django import template

register = template.Library()

NBSP = "\u00a0"
MINUS = "\u2212"


@register.filter
def czk(value: Decimal | None, decimals: int = 0) -> str:
    """Czech crowns with a thousands separator: −12 345 Kč."""
    if value is None:
        return ""
    number = f"{abs(value):,.{decimals}f}".replace(",", NBSP).replace(".", ",")
    sign = MINUS if value < 0 and round(value, decimals) != 0 else ""
    return f"{sign}{number}{NBSP}Kč"


@register.filter
def percent(value: float | None, signed: bool = False) -> str:
    """A rounded percentage; ``signed`` adds + or − for changes."""
    if value is None:
        return ""
    rounded = round(value)
    sign = ("+" if rounded > 0 else MINUS if rounded < 0 else "") if signed else ""
    return f"{sign}{abs(rounded)}{NBSP}%"
