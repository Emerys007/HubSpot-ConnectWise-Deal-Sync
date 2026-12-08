"""Normalize CPQ quote lines to deal value and recurring revenue.

Input is a deliberately small, documented adapter shape. Unknown cycles or
missing terms stop the plan instead of manufacturing a monthly amount.
"""

from __future__ import annotations

from decimal import Decimal, InvalidOperation, ROUND_HALF_UP


CENT = Decimal("0.01")
CYCLE_MONTHS = {"monthly": 1, "quarterly": 3, "semiannual": 6, "annual": 12}


def number(value: object, name: str) -> Decimal:
    try:
        result = Decimal(str(value))
    except (InvalidOperation, ValueError):
        raise ValueError(f"{name} must be a decimal number") from None
    if not result.is_finite() or result < 0:
        raise ValueError(f"{name} must be finite and nonnegative")
    return result


def money(value: Decimal) -> str:
    return str(value.quantize(CENT, rounding=ROUND_HALF_UP))


def summarize(lines: list[dict]) -> dict[str, str]:
    if not isinstance(lines, list) or not lines:
        raise ValueError("CPQ quote has no lines; revenue is held for review")
    monthly = Decimal(0)
    one_time = Decimal(0)
    contract_total = Decimal(0)
    for index, line in enumerate(lines, 1):
        if not isinstance(line, dict):
            raise ValueError(f"quote line {index} is not an object")
        quantity = number(line.get("quantity"), f"line {index} quantity")
        unit_price = number(line.get("unitPrice"), f"line {index} unitPrice")
        if quantity == 0:
            raise ValueError(f"line {index} quantity is zero")
        kind = line.get("kind")
        if kind == "one_time":
            one_time += quantity * unit_price
            contract_total += quantity * unit_price
        elif kind == "recurring":
            cycle = line.get("billingCycle")
            if cycle not in CYCLE_MONTHS:
                raise ValueError(f"line {index} has an unknown billing cycle")
            months = number(line.get("termMonths"), f"line {index} termMonths")
            if months != months.to_integral_value() or months < 1:
                raise ValueError(f"line {index} needs a positive whole-month term")
            cycle_months = CYCLE_MONTHS[cycle]
            if int(months) % cycle_months:
                raise ValueError(f"line {index} term is not a whole number of billing cycles")
            line_monthly = quantity * unit_price / cycle_months
            monthly += line_monthly
            contract_total += line_monthly * months
        else:
            raise ValueError(f"line {index} has an unknown kind")
    return {"mrr": money(monthly), "arr": money(monthly * 12),
            "one_time": money(one_time), "deal_amount": money(contract_total)}
