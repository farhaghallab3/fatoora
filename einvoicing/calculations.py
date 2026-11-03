"""Pure functions that recalculate invoice amounts server-side (no DB access).

Rules (ZATCA / UBL 2.1):
- line_extension_amount = round(quantity * unit_price - discount, 2)
- line tax_amount       = round(line_extension_amount * tax_percent / 100, 2)
- line rounding_amount  = line_extension_amount + line tax_amount
- invoice line_extension_amount = sum(line extension amounts)
- tax_exclusive_amount  = line_extension_amount - allowance_total
- tax_amount            = sum over (category, percent) groups of round(taxable * percent / 100, 2)
- tax_inclusive_amount  = tax_exclusive_amount + tax_amount
- payable_amount        = tax_inclusive_amount
"""
from collections import OrderedDict
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal

TWO_PLACES = Decimal("0.01")
TOLERANCE = Decimal("0.01")
ZERO = Decimal("0.00")


def money(value) -> Decimal:
    return Decimal(value).quantize(TWO_PLACES, rounding=ROUND_HALF_UP)


@dataclass
class LineAmounts:
    line_extension_amount: Decimal
    tax_amount: Decimal
    rounding_amount: Decimal


@dataclass
class TaxSubtotal:
    tax_category: str
    tax_percent: Decimal
    taxable_amount: Decimal
    tax_amount: Decimal


@dataclass
class InvoiceTotals:
    line_extension_amount: Decimal
    allowance_total: Decimal
    tax_exclusive_amount: Decimal
    tax_amount: Decimal
    tax_inclusive_amount: Decimal
    payable_amount: Decimal
    lines: list[LineAmounts] = field(default_factory=list)
    tax_subtotals: list[TaxSubtotal] = field(default_factory=list)

    TOTAL_FIELDS = (
        "line_extension_amount",
        "tax_exclusive_amount",
        "tax_amount",
        "tax_inclusive_amount",
        "payable_amount",
    )

    def as_dict(self) -> dict:
        return {name: getattr(self, name) for name in (*self.TOTAL_FIELDS, "allowance_total")}


def calculate_line(quantity, unit_price, discount, tax_percent) -> LineAmounts:
    net = money(Decimal(quantity) * Decimal(unit_price) - Decimal(discount or 0))
    tax = money(net * Decimal(tax_percent) / Decimal(100))
    return LineAmounts(line_extension_amount=net, tax_amount=tax, rounding_amount=net + tax)


def calculate_totals(lines: list[dict], allowance_total=ZERO) -> InvoiceTotals:
    """lines: dicts with quantity, unit_price, discount, tax_category, tax_percent.

    A document-level allowance reduces the taxable base. It is only supported when all lines
    share one (category, percent) group; callers must validate that first.
    """
    allowance_total = money(allowance_total or 0)
    line_amounts = [
        calculate_line(line["quantity"], line["unit_price"], line.get("discount", 0), line["tax_percent"])
        for line in lines
    ]

    groups: "OrderedDict[tuple[str, Decimal], Decimal]" = OrderedDict()
    for line, amounts in zip(lines, line_amounts):
        key = (line["tax_category"], money(line["tax_percent"]))
        groups[key] = groups.get(key, ZERO) + amounts.line_extension_amount

    if allowance_total and groups:
        first_key = next(iter(groups))
        groups[first_key] -= allowance_total

    subtotals = [
        TaxSubtotal(category, percent, taxable, money(taxable * percent / Decimal(100)))
        for (category, percent), taxable in groups.items()
    ]

    line_extension = sum((a.line_extension_amount for a in line_amounts), ZERO)
    tax_exclusive = line_extension - allowance_total
    tax_amount = sum((s.tax_amount for s in subtotals), ZERO)
    tax_inclusive = tax_exclusive + tax_amount

    return InvoiceTotals(
        line_extension_amount=line_extension,
        allowance_total=allowance_total,
        tax_exclusive_amount=tax_exclusive,
        tax_amount=tax_amount,
        tax_inclusive_amount=tax_inclusive,
        payable_amount=tax_inclusive,
        lines=line_amounts,
        tax_subtotals=subtotals,
    )


def within_tolerance(expected: Decimal, received: Decimal, tolerance: Decimal = TOLERANCE) -> bool:
    return abs(Decimal(expected) - Decimal(received)) <= tolerance
