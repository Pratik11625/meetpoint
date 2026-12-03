"""Split shared costs (fuel, fare, bills) fairly. Pure functions, money in paise so nothing drifts."""
from __future__ import annotations


def to_paise(amount) -> int:
    """Rupees (number or text) to whole paise, rounded to the nearest paisa."""
    from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

    try:
        value = Decimal(str(amount).replace(",", "").strip())
    except (InvalidOperation, ValueError):
        raise ValueError("Enter the amount as a number.") from None
    if not value.is_finite():
        raise ValueError("Enter the amount as a number.")
    if abs(value) > Decimal("1e12"):        # far beyond any real cost; also keeps the arithmetic in range
        raise ValueError("That amount is too large.")
    return int((value * 100).quantize(Decimal(1), rounding=ROUND_HALF_UP))


def inr(paise: int) -> str:
    """Format paise as rupees with Indian digit grouping, for example Rs 1,23,456.50."""
    sign = "-" if paise < 0 else ""
    rupees, p = divmod(abs(int(paise)), 100)
    s = str(rupees)
    if len(s) > 3:
        head, tail = s[:-3], s[-3:]
        parts = []
        while len(head) > 2:
            parts.insert(0, head[-2:])
            head = head[:-2]
        if head:
            parts.insert(0, head)
        s = ",".join(parts) + "," + tail
    return f"{sign}₹{s}.{p:02d}" if p else f"{sign}₹{s}"


def shares(amount_paise: int, member_ids: list[str]) -> dict[str, int]:
    """Equal shares. Leftover paise go to the first people in sorted order, so the total always matches."""
    ids = sorted(set(member_ids))
    if not ids:
        return {}
    base, extra = divmod(int(amount_paise), len(ids))
    return {m: base + (1 if i < extra else 0) for i, m in enumerate(ids)}


def balances(expenses: list[dict], received: frozenset | set = frozenset()) -> dict[str, int]:
    """Net paise per person. Positive: the group owes them. Negative: they owe the group.

    `received` holds (expense_id, friend_id) pairs the payer has ticked as received: those shares are settled
    and no longer count."""
    net: dict[str, int] = {}
    for ex in expenses:
        payer = ex["paid_by"]
        net.setdefault(payer, 0)
        for m, s in shares(ex["amount_paise"], ex["share_with"]).items():
            if m == payer or (ex.get("id"), m) in received:
                continue
            net[m] = net.get(m, 0) - s
            net[payer] += s
    return net


def owed_to(expenses: list[dict], received: frozenset | set, payer: str) -> dict[str, int]:
    """What each friend still owes `payer` (only costs the payer paid, not yet ticked as received)."""
    out: dict[str, int] = {}
    for ex in expenses:
        if ex["paid_by"] != payer:
            continue
        for m, s in shares(ex["amount_paise"], ex["share_with"]).items():
            if m != payer and (ex.get("id"), m) not in received:
                out[m] = out.get(m, 0) + s
    return out


def settle(net: dict[str, int]) -> list[tuple[str, str, int]]:
    """Fewest simple payments that clear everything: [(who pays, who receives, paise)]."""
    debtors = sorted(((m, -v) for m, v in net.items() if v < 0), key=lambda x: (-x[1], x[0]))
    creditors = sorted(((m, v) for m, v in net.items() if v > 0), key=lambda x: (-x[1], x[0]))
    out: list[tuple[str, str, int]] = []
    i = j = 0
    debtors = [list(d) for d in debtors]
    creditors = [list(c) for c in creditors]
    while i < len(debtors) and j < len(creditors):
        pay = min(debtors[i][1], creditors[j][1])
        if pay > 0:
            out.append((debtors[i][0], creditors[j][0], pay))
        debtors[i][1] -= pay
        creditors[j][1] -= pay
        if debtors[i][1] == 0:
            i += 1
        if creditors[j][1] == 0:
            j += 1
    return out
