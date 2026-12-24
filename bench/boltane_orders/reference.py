"""Reference implementations for the BOLTANE-ORDERS benchmark (a WhatsApp restaurant ordering back-end).

These define the truth for the hidden tests. They are never shown to any model. Money is always an integer in minor units
(halalas / fils / cents). Weekday 0 = Monday. Minutes of the day are 0..1439.
"""
import re

_DIGITS = {c: str(i) for i, c in enumerate("٠١٢٣٤٥٦٧٨٩")}
_DIGITS.update({c: str(i) for i, c in enumerate("۰۱۲۳۴۵۶۷۸۹")})
MARK = ("x", "X", "×")


def _is_int(v):
    return isinstance(v, int) and not isinstance(v, bool)


def _ascii_digits(s):
    return "".join(_DIGITS.get(ch, ch) for ch in s)


# 1 -----------------------------------------------------------------------------------------------------------------------------------
def normalize_digits(text):
    if not isinstance(text, str):
        raise ValueError("text must be a string")
    out = []
    for ch in text:
        if ch in _DIGITS:
            out.append(_DIGITS[ch])
        elif ch == "٫":
            out.append(".")
        elif ch == "٬":
            continue
        else:
            out.append(ch)
    return "".join(out)


# 2 -----------------------------------------------------------------------------------------------------------------------------------
def _qty_token(tok):
    if re.fullmatch(r"[0-9]+", tok):
        return int(tok), True
    m = re.fullmatch(r"([0-9]+)[xX×]", tok) or re.fullmatch(r"[xX×]([0-9]+)", tok)
    if m:
        return int(m.group(1)), False
    return None


def parse_item_line(line):
    if not isinstance(line, str):
        raise ValueError("line must be a string")
    toks = _ascii_digits(line).split()
    if not toks:
        raise ValueError("empty line")
    q = _qty_token(toks[0])
    if q is not None:
        n, plain = q
        rest = toks[1:]
        if plain and rest and rest[0] in MARK:
            rest = rest[1:]
    else:
        q = _qty_token(toks[-1])
        if q is not None:
            n, plain = q
            rest = toks[:-1]
            if plain and rest and rest[-1] in MARK:
                rest = rest[:-1]
        else:
            n, rest = 1, toks
    if not rest:
        raise ValueError("no item name")
    if not 1 <= n <= 99:
        raise ValueError("quantity out of range")
    return [n, " ".join(rest).lower()]


# 3 -----------------------------------------------------------------------------------------------------------------------------------
def price_cart(lines, prices, coupon, vat_percent):
    if not _is_int(vat_percent) or vat_percent < 0:
        raise ValueError("bad vat_percent")
    qty = {}
    for name, q in lines:
        if not _is_int(q) or q < 1:
            raise ValueError("bad quantity")
        if name not in prices:
            raise ValueError("unknown item")
        qty[name] = qty.get(name, 0) + q
    if not qty:
        raise ValueError("empty cart")
    subtotal = sum(prices[n] * q for n, q in qty.items())
    discount = 0
    if coupon is not None:
        if not isinstance(coupon, str):
            raise ValueError("coupon must be a string or None")
        c = coupon.strip()
        up = c.upper()
        m = re.fullmatch(r"PCT([0-9]{1,3})", up)
        if m:
            n = int(m.group(1))
            if not 1 <= n <= 100:
                raise ValueError("bad percent")
            discount = subtotal * n // 100
        elif re.fullmatch(r"OFF([0-9]+)", up):
            discount = min(int(up[3:]), subtotal)
        elif up.startswith("BOGO:"):
            item = c[5:]
            if item not in prices:
                raise ValueError("unknown bogo item")
            discount = (qty.get(item, 0) // 2) * prices[item]
        else:
            raise ValueError("bad coupon")
    total = subtotal - discount
    vat = (2 * total * vat_percent + (100 + vat_percent)) // (2 * (100 + vat_percent))
    return {"subtotal": subtotal, "discount": discount, "total": total, "vat": vat, "net": total - vat}


# 4 -----------------------------------------------------------------------------------------------------------------------------------
SURGE_HOURS = (12, 13, 19, 20, 21)


def delivery_fee(distance_km, subtotal, hour, is_member):
    if isinstance(distance_km, bool) or not isinstance(distance_km, (int, float)) or distance_km != distance_km or distance_km < 0:
        raise ValueError("bad distance")
    if not _is_int(subtotal) or subtotal < 0 or not _is_int(hour) or not 0 <= hour <= 23 or not isinstance(is_member, bool):
        raise ValueError("bad argument")
    if distance_km <= 2:
        fee = 500
    elif distance_km <= 5:
        fee = 800
    elif distance_km <= 10:
        fee = 1500
    else:
        raise ValueError("out of delivery range")
    surge = hour in SURGE_HOURS
    if surge:
        fee = (fee * 12 + 499) // 500 * 50
    if is_member:
        fee = min(fee, 700)
    if subtotal >= (15000 if surge else 10000):
        fee = 0
    return fee


# 5 / 6 -------------------------------------------------------------------------------------------------------------------------------
def _check_hours(hours):
    if not isinstance(hours, dict):
        raise ValueError("hours must be a dict")
    for k, spans in hours.items():
        if k not in ("0", "1", "2", "3", "4", "5", "6") or not isinstance(spans, list):
            raise ValueError("bad hours key")
        for sp in spans:
            if not isinstance(sp, list) or len(sp) != 2 or not _is_int(sp[0]) or not _is_int(sp[1]) or not 0 <= sp[0] <= 1439 or not 0 <= sp[1] <= 1440:
                raise ValueError("bad span")


def _open_at(hours, weekday, minute):
    for o, c in hours.get(str(weekday), []):
        if c > o:
            if o <= minute < c:
                return True
        elif minute >= o:
            return True
    for o, c in hours.get(str((weekday - 1) % 7), []):
        if c <= o and minute < c:
            return True
    return False


def is_open(hours, weekday, minute):
    _check_hours(hours)
    if not _is_int(weekday) or not 0 <= weekday <= 6 or not _is_int(minute) or not 0 <= minute <= 1439:
        raise ValueError("bad time")
    return _open_at(hours, weekday, minute)


def next_open(hours, weekday, minute):
    _check_hours(hours)
    if not _is_int(weekday) or not 0 <= weekday <= 6 or not _is_int(minute) or not 0 <= minute <= 1439:
        raise ValueError("bad time")
    for t in range(7 * 1440):
        w = (weekday + (minute + t) // 1440) % 7
        m = (minute + t) % 1440
        if _open_at(hours, w, m):
            return [w, m]
    return None


# 7 -----------------------------------------------------------------------------------------------------------------------------------
def merge_slots(slots, min_gap):
    if not _is_int(min_gap) or min_gap < 0 or not isinstance(slots, list):
        raise ValueError("bad argument")
    for s in slots:
        if not isinstance(s, list) or len(s) != 2 or not _is_int(s[0]) or not _is_int(s[1]) or not 0 <= s[0] < s[1] <= 1440:
            raise ValueError("bad slot")
    out = []
    for s, e in sorted(slots):
        if out and s - out[-1][1] <= min_gap:
            out[-1][1] = max(out[-1][1], e)
        else:
            out.append([s, e])
    return out


# 8 -----------------------------------------------------------------------------------------------------------------------------------
def dedupe_events(events, window):
    if not _is_int(window) or window < 0 or not isinstance(events, list):
        raise ValueError("bad argument")
    for ev in events:
        if not isinstance(ev, list) or len(ev) != 2 or not isinstance(ev[0], str) or not _is_int(ev[1]):
            raise ValueError("bad event")
    last, kept = {}, []
    for i, (eid, t) in enumerate(events):
        if eid in last and abs(t - last[eid]) <= window:
            continue
        last[eid] = t
        kept.append(i)
    return kept


# 9 -----------------------------------------------------------------------------------------------------------------------------------
def loyalty_points(orders, today):
    if not _is_int(today) or not isinstance(orders, list):
        raise ValueError("bad argument")
    base = n = 0
    for o in orders:
        if not isinstance(o, list) or len(o) != 2 or not _is_int(o[0]) or not _is_int(o[1]) or o[1] < 0:
            raise ValueError("bad order")
        day, amount = o
        if 0 <= today - day <= 89:
            n += 1
            base += amount // 100 + (50 if amount >= 20000 else 0)
    tier, mult = ("bronze", 100) if n <= 3 else (("silver", 150) if n <= 9 else ("gold", 200))
    return [base * mult // 100, tier]


# 10 ----------------------------------------------------------------------------------------------------------------------------------
def schedule_slots(orders, slot_minutes, capacity):
    if not _is_int(slot_minutes) or slot_minutes < 1 or not _is_int(capacity) or capacity < 1 or not isinstance(orders, list):
        raise ValueError("bad argument")
    used, out = {}, []
    for o in orders:
        if not isinstance(o, list) or len(o) != 2 or not isinstance(o[0], str) or not _is_int(o[1]) or o[1] < 0:
            raise ValueError("bad order")
        oid, ready = o
        s = -(-ready // slot_minutes) * slot_minutes
        while used.get(s, 0) >= capacity:
            s += slot_minutes
        used[s] = used.get(s, 0) + 1
        out.append([oid, s])
    return out


# 11 ----------------------------------------------------------------------------------------------------------------------------------
VAT = 15


def quote_order(text, menu, coupon, distance_km, hour, is_member):
    if not isinstance(text, str) or not isinstance(menu, dict):
        raise ValueError("bad argument")
    if isinstance(distance_km, bool) or not isinstance(distance_km, (int, float)) or distance_km != distance_km or distance_km < 0 \
            or not _is_int(hour) or not 0 <= hour <= 23 or not isinstance(is_member, bool):
        raise ValueError("bad argument")
    lines = text.replace("\r", "").split("\n")
    parsed, any_line = [], False
    for idx, raw in enumerate(lines, start=1):
        if not raw.strip():
            continue
        any_line = True
        try:
            qty, name = parse_item_line(raw)
        except ValueError:
            return {"ok": False, "error": "bad_line", "line": idx}
        if name not in menu:
            return {"ok": False, "error": "unknown_item", "item": name}
        parsed.append([name, qty])
    if not any_line:
        return {"ok": False, "error": "empty"}
    try:
        priced = price_cart(parsed, menu, coupon, VAT)
    except ValueError:
        return {"ok": False, "error": "bad_coupon"}
    if distance_km > 10:
        return {"ok": False, "error": "out_of_range"}
    fee = delivery_fee(distance_km, priced["total"], hour, is_member)
    merged = {}
    for name, q in parsed:
        merged[name] = merged.get(name, 0) + q
    items = [[n, q, menu[n] * q] for n, q in sorted(merged.items())]
    return {"ok": True, "items": items, "subtotal": priced["subtotal"], "discount": priced["discount"], "vat": priced["vat"],
            "delivery": fee, "total_due": priced["total"] + fee}


ALL = {f.__name__: f for f in (normalize_digits, parse_item_line, price_cart, delivery_fee, is_open, next_open, merge_slots, dedupe_events,
                               loyalty_points, schedule_slots, quote_order)}
