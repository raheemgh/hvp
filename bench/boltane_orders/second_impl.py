"""A second, independent implementation of the 11 functions, written from the SPEC TEXT ALONE (units.SPEC) in a deliberately different style
(no regex, absolute weekly-minute arithmetic instead of spill logic, interval sweeps). If it disagrees with reference.py on any input, the spec
is ambiguous or one of the two is wrong. It is a test-support file: it is never shown to any model."""

AR = "٠١٢٣٤٥٦٧٨٩"
EA = "۰۱۲۳۴۵۶۷۸۹"
BOOLS = (True, False)


def isint(v):
    return type(v) is int


def _asc(s):
    o = []
    for ch in s:
        if ch in AR:
            o.append(chr(48 + AR.index(ch)))
        elif ch in EA:
            o.append(chr(48 + EA.index(ch)))
        else:
            o.append(ch)
    return "".join(o)


def normalize_digits(text):
    if type(text) is not str:
        raise ValueError
    res = ""
    for ch in text:
        if ch == "\u066b":
            res += "."
        elif ch == "\u066c":
            pass
        else:
            res += _asc(ch)
    return res


def _alldigits(t):
    return len(t) > 0 and all("0" <= c <= "9" for c in t)


def _qty(tok):
    """-> (number, digits_only) or None"""
    if _alldigits(tok):
        return int(tok), True
    if len(tok) >= 2 and tok[-1] in "xX×" and _alldigits(tok[:-1]):
        return int(tok[:-1]), False
    if len(tok) >= 2 and tok[0] in "xX×" and _alldigits(tok[1:]):
        return int(tok[1:]), False
    return None


def parse_item_line(line):
    if type(line) is not str:
        raise ValueError
    t = _asc(line).split()
    if len(t) == 0:
        raise ValueError
    first, last = _qty(t[0]), _qty(t[-1])
    if first:
        n, only = first
        rest = t[1:]
        if only and rest and rest[0] in ("x", "X", "×"):
            del rest[0]
    elif last:
        n, only = last
        rest = t[:-1]
        if only and rest and rest[-1] in ("x", "X", "×"):
            rest.pop()
    else:
        n, rest = 1, t
    if not rest or n < 1 or n > 99:
        raise ValueError
    return [n, " ".join(rest).lower()]


def price_cart(lines, prices, coupon, vat_percent):
    if not isint(vat_percent) or vat_percent < 0 or not lines:
        raise ValueError
    merged = {}
    for pair in lines:
        nm, q = pair[0], pair[1]
        if not isint(q) or q < 1 or nm not in prices:
            raise ValueError
        merged[nm] = merged.get(nm, 0) + q
    sub = 0
    for nm in merged:
        sub += prices[nm] * merged[nm]
    disc = 0
    if coupon is not None:
        if type(coupon) is not str:
            raise ValueError
        c = coupon.strip()
        head = c[:3].upper()
        if head == "PCT" and 4 <= len(c) <= 6 and c[3:].isascii() and c[3:].isdigit():
            n = int(c[3:])
            if n < 1 or n > 100:
                raise ValueError
            disc = sub * n // 100
        elif head == "OFF" and len(c) > 3 and c[3:].isascii() and c[3:].isdigit():
            disc = min(int(c[3:]), sub)
        elif c[:5].upper() == "BOGO:":
            it = c[5:]
            if it not in prices:
                raise ValueError
            disc = merged.get(it, 0) // 2 * prices[it]
        else:
            raise ValueError
    tot = sub - disc
    # round-half-up of tot*v/(100+v) using exact integer comparison of the remainder
    num, den = tot * vat_percent, 100 + vat_percent
    q, rem = divmod(num, den)
    if rem * 2 >= den:
        q += 1
    return {"subtotal": sub, "discount": disc, "total": tot, "vat": q, "net": tot - q}


def delivery_fee(distance_km, subtotal, hour, is_member):
    if type(distance_km) not in (int, float) or not distance_km >= 0:
        raise ValueError
    if not isint(subtotal) or subtotal < 0 or not isint(hour) or hour < 0 or hour > 23 or is_member not in BOOLS or type(is_member) is not bool:
        raise ValueError
    if distance_km > 10:
        raise ValueError
    fee = 500 if distance_km <= 2 else 800 if distance_km <= 5 else 1500
    surge = hour in (12, 13, 19, 20, 21)
    if surge:
        fee = 50 * ((fee * 6 + 249) // 250)  # ceil(fee * 1.2 / 50) * 50
    if is_member and fee > 700:
        fee = 700
    if subtotal >= (15000 if surge else 10000):
        fee = 0
    return fee


# ---- hours: convert every span to absolute minutes on a 7-day circle and test membership there -----------------------------------------------
def _week_spans(hours):
    if type(hours) is not dict:
        raise ValueError
    out = []
    for k in hours:
        if k not in "0123456" or len(k) != 1:
            raise ValueError
        if type(hours[k]) is not list:
            raise ValueError
    for k in hours:
        for sp in hours[k]:
            if type(sp) is not list or len(sp) != 2 or not isint(sp[0]) or not isint(sp[1]):
                raise ValueError
            if sp[0] < 0 or sp[0] > 1439 or sp[1] < 0 or sp[1] > 1440:
                raise ValueError
            base = int(k) * 1440
            length = sp[1] - sp[0] if sp[1] > sp[0] else 1440 - sp[0] + sp[1]
            out.append((base + sp[0], length))
    return out


def _check_time(weekday, minute):
    if not isint(weekday) or not isint(minute) or weekday < 0 or weekday > 6 or minute < 0 or minute > 1439:
        raise ValueError


def is_open(hours, weekday, minute):
    spans = _week_spans(hours)
    _check_time(weekday, minute)
    p = weekday * 1440 + minute
    return any((p - start) % 10080 < length for start, length in spans)


def next_open(hours, weekday, minute):
    spans = _week_spans(hours)
    _check_time(weekday, minute)
    p = weekday * 1440 + minute
    best = None
    for start, length in spans:
        if (p - start) % 10080 < length:
            d = 0
        else:
            d = (start - p) % 10080
        if d <= 10079 and (best is None or d < best):
            best = d
    if best is None:
        return None
    q = p + best
    return [q // 1440 % 7, q % 1440]


def merge_slots(slots, min_gap):
    if type(slots) is not list or not isint(min_gap) or min_gap < 0:
        raise ValueError
    for s in slots:
        if type(s) is not list or len(s) != 2 or not isint(s[0]) or not isint(s[1]) or not (0 <= s[0] < s[1] <= 1440):
            raise ValueError
    items = sorted(tuple(s) for s in slots)
    res = []
    for a, b in items:
        if res and a - res[-1][1] <= min_gap:
            if b > res[-1][1]:
                res[-1][1] = b
        else:
            res.append([a, b])
    return res


def dedupe_events(events, window):
    if type(events) is not list or not isint(window) or window < 0:
        raise ValueError
    for e in events:
        if type(e) is not list or len(e) != 2 or type(e[0]) is not str or not isint(e[1]):
            raise ValueError
    mem = {}
    keep = []
    for i in range(len(events)):
        k, t = events[i]
        if k in mem and abs(t - mem[k]) <= window:
            continue
        mem[k] = t
        keep.append(i)
    return keep


def loyalty_points(orders, today):
    if type(orders) is not list or not isint(today):
        raise ValueError
    for o in orders:
        if type(o) is not list or len(o) != 2 or not isint(o[0]) or not isint(o[1]) or o[1] < 0:
            raise ValueError
    use = [o for o in orders if 0 <= today - o[0] <= 89]
    pts = sum(o[1] // 100 for o in use) + 50 * sum(1 for o in use if o[1] >= 20000)
    n = len(use)
    if n >= 10:
        return [pts * 2, "gold"]
    if n >= 4:
        return [pts * 3 // 2, "silver"]
    return [pts, "bronze"]


def schedule_slots(orders, slot_minutes, capacity):
    if type(orders) is not list or not isint(slot_minutes) or slot_minutes < 1 or not isint(capacity) or capacity < 1:
        raise ValueError
    for o in orders:
        if type(o) is not list or len(o) != 2 or type(o[0]) is not str or not isint(o[1]) or o[1] < 0:
            raise ValueError
    load = {}
    res = []
    for oid, ready in orders:
        k = (ready + slot_minutes - 1) // slot_minutes
        while load.get(k, 0) >= capacity:
            k += 1
        load[k] = load.get(k, 0) + 1
        res.append([oid, k * slot_minutes])
    return res


def quote_order(text, menu, coupon, distance_km, hour, is_member):
    if type(text) is not str or type(menu) is not dict:
        raise ValueError
    if type(distance_km) not in (int, float) or not distance_km >= 0 or not isint(hour) or not (0 <= hour <= 23) or type(is_member) is not bool:
        raise ValueError
    rows = text.replace("\r", "").split("\n")
    pairs = []
    for n in range(len(rows)):
        if rows[n].strip() == "":
            continue
        try:
            q, name = parse_item_line(rows[n])
        except ValueError:
            return {"ok": False, "error": "bad_line", "line": n + 1}
        if name not in menu:
            return {"ok": False, "error": "unknown_item", "item": name}
        pairs.append([name, q])
    if not pairs:
        return {"ok": False, "error": "empty"}
    try:
        c = price_cart(pairs, menu, coupon, 15)
    except ValueError:
        return {"ok": False, "error": "bad_coupon"}
    if distance_km > 10:
        return {"ok": False, "error": "out_of_range"}
    fee = delivery_fee(distance_km, c["total"], hour, is_member)
    qs = {}
    for name, q in pairs:
        qs[name] = qs.get(name, 0) + q
    names = sorted(qs)
    return {"ok": True, "items": [[nm, qs[nm], menu[nm] * qs[nm]] for nm in names], "subtotal": c["subtotal"], "discount": c["discount"],
            "vat": c["vat"], "delivery": fee, "total_due": c["total"] + fee}


ALL = {f.__name__: f for f in (normalize_digits, parse_item_line, price_cart, delivery_fee, is_open, next_open, merge_slots, dedupe_events,
                               loyalty_points, schedule_slots, quote_order)}
