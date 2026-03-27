from __future__ import annotations

from decimal import Decimal

ZERO = Decimal("0.00")
ONE_HUNDRED = Decimal("100.00")


def decimalize(value: Decimal | float | int | str | None) -> Decimal:
    if value in (None, ""):
        return ZERO
    if isinstance(value, Decimal):
        return value.quantize(Decimal("0.01"))
    return Decimal(str(value)).quantize(Decimal("0.01"))


def as_float(value: Decimal | None) -> float:
    return float(value or ZERO)


__all__ = ["ZERO", "ONE_HUNDRED", "decimalize", "as_float"]
