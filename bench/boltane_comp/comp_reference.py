"""Reference implementations for the BOLTANE-COMP benchmark: six COMPOSITE functions built from the BOLTANE-ORDERS functions.

Part 1 is a VERBATIM copy of bench/boltane_orders/reference.py (everything above its `ALL` registry); the original pack is never modified.
Part 2 holds the modified copy (`delivery_fee_m`) and the six composites. These define the truth for the hidden tests and are never shown to any model.
Money is always an integer in minor units. Weekday 0 = Monday. Minutes of the day are 0..1439. A bool is never accepted where an int is expected.
"""
# ======================================================= PART 1: verbatim copy of boltane_orders/reference.py =======================================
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


# ======================================================= PART 2: modified copy and the six composites =================================================
def delivery_fee_m(distance_km, subtotal, hour, is_member):
    """Modified copy of delivery_fee: a MEMBER gets free delivery from 8000 (12000 during surge hours); a non-member keeps 10000 (15000 during surge)."""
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
    if subtotal >= ((12000 if surge else 8000) if is_member else (15000 if surge else 10000)):
        fee = 0
    return fee


def _vat_of(total):
    return (2 * total * VAT + (100 + VAT)) // (2 * (100 + VAT))


# C1 ---------------------------------------------------------------------------------------------------------------------------------------
def quote_v3(text, menu, coupon, distance_km, hour, is_member, orders, today, redeem):
    if not isinstance(text, str) or not isinstance(menu, dict):
        raise ValueError("bad argument")
    if isinstance(distance_km, bool) or not isinstance(distance_km, (int, float)) or distance_km != distance_km or distance_km < 0 \
            or not _is_int(hour) or not 0 <= hour <= 23 or not isinstance(is_member, bool) or not isinstance(redeem, bool):
        raise ValueError("bad argument")
    points = loyalty_points(orders, today)[0]
    parsed, any_line = [], False
    for idx, raw in enumerate(text.replace("\r", "").split("\n"), start=1):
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
    code = normalize_digits(coupon) if isinstance(coupon, str) else coupon
    try:
        priced = price_cart(parsed, menu, code, VAT)
    except ValueError:
        return {"ok": False, "error": "bad_coupon"}
    if distance_km > 10:
        return {"ok": False, "error": "out_of_range"}
    redeemed = min(points, priced["total"] * 20 // 100) if redeem else 0
    total = priced["total"] - redeemed
    fee = delivery_fee_m(distance_km, total, hour, is_member)
    exact = total + fee
    due = (exact + 25) // 50 * 50
    merged = {}
    for name, q in parsed:
        merged[name] = merged.get(name, 0) + q
    items = [[n, q, menu[n] * q] for n, q in sorted(merged.items())]
    return {"ok": True, "items": items, "subtotal": priced["subtotal"], "discount": priced["discount"], "redeemed": redeemed, "vat": _vat_of(total),
            "delivery": fee, "rounding": due - exact, "total_due": due, "points_left": points - redeemed}


# C2 ---------------------------------------------------------------------------------------------------------------------------------------
def intake_batch(events, window, menu):
    if not isinstance(events, list) or not _is_int(window) or window < 0 or not isinstance(menu, dict):
        raise ValueError("bad argument")
    for ev in events:
        if not isinstance(ev, list) or len(ev) != 3 or not isinstance(ev[0], str) or not _is_int(ev[1]) or not isinstance(ev[2], str):
            raise ValueError("bad event")
    kept = dedupe_events([[normalize_digits(ev[0]).strip().lower(), ev[1]] for ev in events], window)
    kept_set = set(kept)
    dropped = [i for i in range(len(events)) if i not in kept_set]
    results, grand, ok_count = [], 0, 0
    for i in kept:
        res = {"index": i, "id": events[i][0]}
        parsed, coupon, problem = [], None, None
        for n, raw in enumerate(events[i][2].replace("\r", "").split("\n"), start=1):
            if not raw.strip():
                continue
            s = normalize_digits(raw).strip()
            if s[:7].lower() == "coupon:":
                if coupon is not None:
                    problem = {"status": "bad_line", "line": n}
                    break
                coupon = s[7:].strip()
                continue
            try:
                qty, name = parse_item_line(raw)
            except ValueError:
                problem = {"status": "bad_line", "line": n}
                break
            if name not in menu:
                problem = {"status": "unknown_item", "item": name}
                break
            parsed.append([name, qty])
        if problem is None and not parsed:
            problem = {"status": "empty"}
        if problem is not None:
            res.update(problem)
        else:
            try:
                priced = price_cart(parsed, menu, coupon, VAT)
                res.update(status="ok", total=priced["total"], vat=priced["vat"])
                grand += priced["total"]
                ok_count += 1
            except ValueError:
                res.update(status="bad_coupon")
        results.append(res)
    return {"results": results, "dropped": dropped, "grand_total": grand, "ok_count": ok_count}


# C3 ---------------------------------------------------------------------------------------------------------------------------------------
def _moment(weekday, minute, k):
    t = minute + k
    return (weekday + t // 1440) % 7, t % 1440


def accept_order(hours, weekday, minute, distance_km, subtotal, is_member):
    open_now = is_open(hours, weekday, minute)
    delivery_fee(distance_km, subtotal, 12, is_member)
    first_closed = None
    if open_now:
        for k in range(1, 15):
            w, m = _moment(weekday, minute, k)
            if not is_open(hours, w, m):
                first_closed = [w, m]
                break
    if open_now and first_closed is None:
        status, service = "now", [weekday, minute]
    elif open_now:
        status, service = "deferred_closing", next_open(hours, first_closed[0], first_closed[1])
    else:
        status, service = "deferred_closed", next_open(hours, weekday, minute)
    if service is None:
        return {"status": "unavailable", "service": None, "fee": None}
    fee = delivery_fee(distance_km, subtotal, service[1] // 60, is_member)
    if status != "now" and subtotal >= 5000:
        fee = max(0, fee - 200)
    return {"status": status, "service": service, "fee": fee}


# C4 ---------------------------------------------------------------------------------------------------------------------------------------
def slot_plan(orders, slot_minutes, capacity, min_gap, dup_window):
    if not isinstance(orders, list) or not _is_int(slot_minutes) or slot_minutes < 1 or not _is_int(capacity) or capacity < 1 \
            or not _is_int(min_gap) or min_gap < 0 or not _is_int(dup_window) or dup_window < 0:
        raise ValueError("bad argument")
    for o in orders:
        if not isinstance(o, list) or len(o) != 2 or not isinstance(o[0], str) or not _is_int(o[1]) or o[1] < 0:
            raise ValueError("bad order")
    kept = dedupe_events(orders, dup_window)
    kept_set = set(kept)
    dropped = [i for i in range(len(orders)) if i not in kept_set]
    express = [i for i in kept if orders[i][0].startswith("x-")]
    normal = [i for i in kept if not orders[i][0].startswith("x-")]
    slot_of = {}
    for lane, cap in ((express, 1), (normal, capacity)):
        for i, (_oid, s) in zip(lane, schedule_slots([orders[i] for i in lane], slot_minutes, cap), strict=True):
            slot_of[i] = s
    slots = [[orders[i][0], slot_of[i]] for i in kept]
    busy = merge_slots([[s, min(1440, s + slot_minutes)] for _, s in slots if s < 1440], min_gap)
    return {"slots": slots, "busy": busy, "dropped": dropped}


# C5 ---------------------------------------------------------------------------------------------------------------------------------------
def refund_quote(lines, prices, coupon, distance_km, hour, is_member, returned, delivered):
    if not isinstance(delivered, bool) or not isinstance(returned, list):
        raise ValueError("bad argument")
    orig = price_cart(lines, prices, coupon, VAT)
    fee0 = delivery_fee(distance_km, orig["total"], hour, is_member)
    have = {}
    for name, q in lines:
        have[name] = have.get(name, 0) + q
    for r in returned:
        if not isinstance(r, list) or len(r) != 2 or not isinstance(r[0], str) or not _is_int(r[1]) or r[1] < 1:
            raise ValueError("bad return")
        if have.get(r[0], 0) < r[1]:
            raise ValueError("cannot return more than ordered")
        have[r[0]] -= r[1]
    left = [[n, q] for n, q in have.items() if q > 0]
    if left:
        rem = price_cart(left, prices, coupon, VAT)
        rem_total, rem_vat, rem_fee = rem["total"], rem["vat"], delivery_fee(distance_km, rem["total"], hour, is_member)
    else:
        rem_total = rem_vat = rem_fee = 0
    goods = orig["total"] - rem_total
    delivery = 0 if delivered else fee0 - rem_fee
    return {"goods_refund": goods, "vat_refund": orig["vat"] - rem_vat, "delivery_refund": delivery, "refund_total": goods + delivery,
            "points_clawback": loyalty_points([[0, orig["total"]]], 0)[0] - loyalty_points([[0, rem_total]], 0)[0]}


# C6 ---------------------------------------------------------------------------------------------------------------------------------------
def hours_report(hours, weekday, minute):
    open_now = is_open(hours, weekday, minute)
    per_day = {d: [] for d in range(7)}
    for k, spans in hours.items():
        d = int(k)
        for o, c in spans:
            if c > o:
                per_day[d].append([o, c])
            else:
                per_day[d].append([o, 1440])
                if c > 0:
                    per_day[(d + 1) % 7].append([0, c])
    normalized = {}
    for d in range(7):
        merged = merge_slots(per_day[d], 0)
        if merged:
            normalized[str(d)] = merged
    week = sorted([int(d) * 1440 + s, int(d) * 1440 + e] for d, spans in normalized.items() for s, e in spans)
    runs = []
    for s, e in week:
        if runs and s <= runs[-1][1]:
            runs[-1][1] = max(runs[-1][1], e)
        else:
            runs.append([s, e])
    if not runs:
        longest = 7 * 1440
    else:
        gaps = [runs[i + 1][0] - runs[i][1] for i in range(len(runs) - 1)] + [runs[0][0] + 7 * 1440 - runs[-1][1]]
        longest = max(gaps)
    return {"normalized": normalized, "weekly_minutes": sum(e - s for s, e in week), "open_now": open_now,
            "next_open": next_open(hours, weekday, minute), "longest_closed": longest}


COMPOSITES = (quote_v3, intake_batch, accept_order, slot_plan, refund_quote, hours_report)
ALL = {f.__name__: f for f in COMPOSITES}
