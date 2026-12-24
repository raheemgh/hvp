"""BOLTANE-HARD reference implementations: the hidden truth. Six larger rule engines (cron, kitchen scheduling, loyalty ledger, inventory
allocation, A1 notation, invoice with discount allocation). Written from the spec texts in units.py; second_impl.py is a second, independently
structured implementation. Test-support file: the pyramid and the external models never see it."""
import datetime
import re

ALL = {}


def _reg(f):
    ALL[f.__name__] = f
    return f


def _isint(x):
    return isinstance(x, int) and not isinstance(x, bool)


# ---- 1. cron_next -------------------------------------------------------------------------------------------------------------------------
_NUM = re.compile(r"[0-9]+\Z")
_RANGE = re.compile(r"([0-9]+)-([0-9]+)\Z")
_LIMITS = ((0, 59), (0, 23), (1, 31), (1, 12), (0, 7))


def _cron_field(text, lo, hi):
    out = set()
    for item in text.split(","):
        if item == "":
            raise ValueError("empty item")
        step = None
        body = item
        if "/" in item:
            body, _, s = item.partition("/")
            if not _NUM.match(s) or int(s) < 1:
                raise ValueError("bad step")
            step = int(s)
        if body == "*":
            a, b = lo, hi
        elif _RANGE.match(body):
            a, b = (int(g) for g in _RANGE.match(body).groups())
            if a > b:
                raise ValueError("reversed range")
        elif _NUM.match(body) and step is None:
            a = b = int(body)
        else:
            raise ValueError("bad item")
        if not (lo <= a <= hi and lo <= b <= hi):
            raise ValueError("out of range")
        out.update(range(a, b + 1, step or 1))
    return out


def _days_in_month(y, m):
    return (31, 29 if (y % 4 == 0 and (y % 100 != 0 or y % 400 == 0)) else 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31)[m - 1]


@_reg
def cron_next(expr, after):
    if not isinstance(expr, str):
        raise ValueError("expr")
    fields = expr.split()
    if len(fields) != 5:
        raise ValueError("fields")
    sets = [_cron_field(f, lo, hi) for f, (lo, hi) in zip(fields, _LIMITS, strict=True)]
    if not isinstance(after, list) or len(after) != 5 or not all(_isint(x) for x in after):
        raise ValueError("after")
    y, mo, d, h, mi = after
    if not (1970 <= y <= 2099 and 1 <= mo <= 12 and 1 <= d <= _days_in_month(y, mo) and 0 <= h <= 23 and 0 <= mi <= 59):
        raise ValueError("after")
    minutes, hours = sorted(sets[0]), sorted(sets[1])
    doms, months = sets[2], sets[3]
    dows = {v % 7 for v in sets[4]}
    both = fields[2] != "*" and fields[4] != "*"
    day = datetime.date(y, mo, d)
    last = datetime.date(2099, 12, 31)
    first = True
    while day <= last:
        if day.month in months:
            dom_ok = day.day in doms
            dow_ok = day.isoweekday() % 7 in dows
            if (dom_ok or dow_ok) if both else (dom_ok and dow_ok):
                for hh in hours:
                    for mm in minutes:
                        if first and (hh, mm) <= (h, mi):
                            continue
                        return [day.year, day.month, day.day, hh, mm]
        first = False
        day += datetime.timedelta(days=1)
    return None


# ---- 2. kitchen_plan ----------------------------------------------------------------------------------------------------------------------
@_reg
def kitchen_plan(orders, stations):
    if not isinstance(stations, dict) or not stations:
        raise ValueError("stations")
    for name, spec in stations.items():
        if not isinstance(name, str) or not isinstance(spec, list) or len(spec) != 2:
            raise ValueError("station")
        cap, close = spec
        if not _isint(cap) or cap < 1 or not (close is None or (_isint(close) and close >= 0)):
            raise ValueError("station")
    if not isinstance(orders, list) or not orders:
        raise ValueError("orders")
    seen = set()
    for o in orders:
        if not isinstance(o, list) or len(o) != 4:
            raise ValueError("order")
        oid, placed, due, items = o
        if not isinstance(oid, str) or oid in seen or not _isint(placed) or placed < 0 or not _isint(due) or due < 0:
            raise ValueError("order")
        seen.add(oid)
        if not isinstance(items, list) or not items:
            raise ValueError("items")
        for it in items:
            if not isinstance(it, list) or len(it) != 2 or not isinstance(it[0], str) or it[0] not in stations or not _isint(it[1]) or it[1] < 1:
                raise ValueError("item")
    n = len(orders)
    nxt = [0] * n
    ready_at = [o[1] for o in orders]
    active = [False] * n
    dropped = [False] * n
    finish = [None] * n
    slots = {s: [None] * spec[0] for s, spec in stations.items()}
    t = min(o[1] for o in orders)
    while True:
        for sl in slots.values():
            for i, run in enumerate(sl):
                if run is not None and run[0] <= t:
                    oi = run[1]
                    sl[i] = None
                    active[oi] = False
                    ready_at[oi] = run[0]
                    if nxt[oi] == len(orders[oi][3]):
                        finish[oi] = run[0]
        for s, sl in slots.items():
            close = stations[s][1]
            while True:
                ready = [oi for oi in range(n) if not active[oi] and not dropped[oi] and nxt[oi] < len(orders[oi][3]) and ready_at[oi] <= t
                         and orders[oi][3][nxt[oi]][0] == s]
                if not ready:
                    break
                if close is not None and t >= close:
                    for oi in ready:
                        dropped[oi] = True
                    break
                free = [i for i, run in enumerate(sl) if run is None]
                if not free:
                    break
                oi = min(ready, key=lambda k: (0 if orders[k][2] - orders[k][1] <= 10 else 1, orders[k][2], k))
                dur = orders[oi][3][nxt[oi]][1]
                sl[free[0]] = (t + dur, oi)
                active[oi] = True
                nxt[oi] += 1
        times = [run[0] for sl in slots.values() for run in sl if run is not None]
        times += [ready_at[oi] for oi in range(n) if not active[oi] and not dropped[oi] and nxt[oi] < len(orders[oi][3]) and ready_at[oi] > t]
        if not times:
            break
        t = min(times)
    return [[o[0], finish[i], None if finish[i] is None else max(0, finish[i] - o[2])] for i, o in enumerate(orders)]


# ---- 3. loyalty_ledger --------------------------------------------------------------------------------------------------------------------
@_reg
def loyalty_ledger(events, rules, at_day):
    if not isinstance(rules, dict) or set(rules) != {"expiry_days", "window_days", "tiers"}:
        raise ValueError("rules")
    expiry, window, tiers = rules["expiry_days"], rules["window_days"], rules["tiers"]
    if not _isint(expiry) or expiry < 1 or not _isint(window) or window < 1 or not isinstance(tiers, list) or not tiers:
        raise ValueError("rules")
    prev = -1
    for t in tiers:
        if (not isinstance(t, list) or len(t) != 3 or not _isint(t[0]) or not isinstance(t[1], str) or not t[1] or not _isint(t[2]) or t[2] < 100
                or t[0] <= prev):
            raise ValueError("tiers")
        prev = t[0]
    if tiers[0][0] != 0:
        raise ValueError("tiers")
    if not isinstance(events, list) or not _isint(at_day) or at_day < 0:
        raise ValueError("events")
    last = 0
    for e in events:
        if (not isinstance(e, list) or len(e) != 3 or not _isint(e[0]) or e[0] < last or e[1] not in ("earn", "redeem") or not _isint(e[2])
                or e[2] < 1):
            raise ValueError("event")
        last = e[0]
    if at_day < last:
        raise ValueError("at_day")
    lots, earns, rejected = [], [], []

    def tier_at(day):
        q = sum(b for d, b in earns if day - window + 1 <= d <= day)
        cur = tiers[0]
        for t in tiers:
            if q >= t[0]:
                cur = t
        return cur

    for i, (d, kind, amount) in enumerate(events):
        if kind == "earn":
            pts = amount * tier_at(d)[2] // 100
            earns.append((d, amount))
            if pts > 0:
                lots.append([d, pts])
        else:
            valid = [lot for lot in lots if lot[0] + expiry > d and lot[1] > 0]
            if sum(lot[1] for lot in valid) < amount:
                rejected.append(i)
                continue
            need = amount
            for lot in valid:
                take = min(need, lot[1])
                lot[1] -= take
                need -= take
                if need == 0:
                    break
    live = [lot for lot in lots if lot[0] + expiry > at_day and lot[1] > 0]
    return {"balance": sum(lot[1] for lot in lots if lot[0] + expiry > at_day), "expired": sum(lot[1] for lot in lots if lot[0] + expiry <= at_day),
            "tier": tier_at(at_day)[1], "rejected": rejected, "lots": [[lot[0], lot[1]] for lot in live]}


# ---- 4. inventory_alloc -------------------------------------------------------------------------------------------------------------------
@_reg
def inventory_alloc(stock, subs, orders):
    if not isinstance(stock, dict) or not stock:
        raise ValueError("stock")
    for k, v in stock.items():
        if not isinstance(k, str) or not _isint(v) or v < 0:
            raise ValueError("stock")
    if not isinstance(subs, dict):
        raise ValueError("subs")
    for k, lst in subs.items():
        if k not in stock or not isinstance(lst, list) or len(set(map(repr, lst))) != len(lst):
            raise ValueError("subs")
        for s in lst:
            if not isinstance(s, str) or s not in stock or s == k:
                raise ValueError("subs")
    if not isinstance(orders, list):
        raise ValueError("orders")
    seen = set()
    for o in orders:
        if not isinstance(o, list) or len(o) != 4:
            raise ValueError("order")
        oid, pr, lines, partial = o
        if not isinstance(oid, str) or oid in seen or not _isint(pr) or not isinstance(partial, bool) or not isinstance(lines, list) or not lines:
            raise ValueError("order")
        seen.add(oid)
        for ln in lines:
            if not isinstance(ln, list) or len(ln) != 2 or not isinstance(ln[0], str) or ln[0] not in stock or not _isint(ln[1]) or ln[1] < 1:
                raise ValueError("line")
    stock = dict(stock)
    result = {}
    for i in sorted(range(len(orders)), key=lambda k: (-orders[k][1], k)):
        oid, _, lines, partial = orders[i]
        local = dict(stock)
        alloc = {}
        short = False
        for sku, qty in lines:
            need = qty
            for cand in [sku, *subs.get(sku, [])]:
                if need == 0:
                    break
                take = min(need, local[cand])
                if take:
                    local[cand] -= take
                    alloc[cand] = alloc.get(cand, 0) + take
                    need -= take
            if need:
                short = True
        if short and (not partial or not alloc):
            result[i] = [oid, "rejected", []]
        else:
            stock = local
            result[i] = [oid, "partial" if short else "filled", [[k, v] for k, v in alloc.items()]]
    return {"orders": [result[i] for i in range(len(orders))], "stock": stock}


# ---- 5. a1_range --------------------------------------------------------------------------------------------------------------------------
_CELL = re.compile(r"\$?([A-Za-z]{1,3})\$?([1-9][0-9]*)\Z")
_COLONLY = re.compile(r"\$?([A-Za-z]{1,3})\Z")
_ROWONLY = re.compile(r"\$?([1-9][0-9]*)\Z")
_SHEET = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\Z")


def _col_number(letters):
    n = 0
    for ch in letters.upper():
        n = n * 26 + (ord(ch) - 64)
    return n


@_reg
def a1_range(ref, max_rows, max_cols):
    if not isinstance(ref, str) or not _isint(max_rows) or max_rows < 1 or not _isint(max_cols) or max_cols < 1:
        raise ValueError("args")
    sheet, rest = None, ref
    if ref.startswith("'"):
        i, buf = 1, []
        while True:
            if i >= len(ref):
                raise ValueError("unterminated")
            if ref[i] == "'":
                if i + 1 < len(ref) and ref[i + 1] == "'":
                    buf.append("'")
                    i += 2
                    continue
                break
            buf.append(ref[i])
            i += 1
        if i + 1 >= len(ref) or ref[i + 1] != "!" or not buf:
            raise ValueError("sheet")
        sheet, rest = "".join(buf), ref[i + 2:]
    elif "!" in ref:
        name, _, rest = ref.partition("!")
        if not _SHEET.match(name):
            raise ValueError("sheet")
        sheet = name
    parts = rest.split(":")
    kinds = []
    for p in parts:
        if _CELL.match(p):
            m = _CELL.match(p)
            kinds.append(("cell", _col_number(m.group(1)), int(m.group(2))))
        elif _COLONLY.match(p):
            kinds.append(("col", _col_number(_COLONLY.match(p).group(1)), None))
        elif _ROWONLY.match(p):
            kinds.append(("row", None, int(_ROWONLY.match(p).group(1))))
        else:
            raise ValueError("endpoint")
    for _, c, r in kinds:
        if (c is not None and c > max_cols) or (r is not None and r > max_rows):
            raise ValueError("bounds")
    shape = tuple(k[0] for k in kinds)
    if shape == ("cell",):
        return [sheet, kinds[0][2], kinds[0][1], kinds[0][2], kinds[0][1]]
    if shape == ("cell", "cell"):
        (_, c1, r1), (_, c2, r2) = kinds
        return [sheet, min(r1, r2), min(c1, c2), max(r1, r2), max(c1, c2)]
    if shape == ("col", "col"):
        return [sheet, 1, min(kinds[0][1], kinds[1][1]), max_rows, max(kinds[0][1], kinds[1][1])]
    if shape == ("row", "row"):
        return [sheet, min(kinds[0][2], kinds[1][2]), 1, max(kinds[0][2], kinds[1][2]), max_cols]
    if shape == ("cell", "col"):
        return [sheet, kinds[0][2], min(kinds[0][1], kinds[1][1]), max_rows, max(kinds[0][1], kinds[1][1])]
    raise ValueError("shape")


# ---- 6. quote_v2 --------------------------------------------------------------------------------------------------------------------------
_PCT = re.compile(r"PCT([0-9]{1,2})\Z")
_OFF = re.compile(r"OFF([0-9]+)\Z")
_CATC = re.compile(r"(?i:CAT):([^:]+):([0-9]{1,3})\Z")


@_reg
def quote_v2(lines, menu, coupons, member):
    if not isinstance(menu, dict) or not menu or not isinstance(member, bool) or not isinstance(coupons, list) or len(coupons) > 2:
        raise ValueError("args")
    for name, e in menu.items():
        if (not isinstance(name, str) or not isinstance(e, list) or len(e) != 3 or not _isint(e[0]) or e[0] < 0 or not _isint(e[1])
                or e[1] not in (0, 5, 15, 20) or not isinstance(e[2], str) or not e[2] or ":" in e[2]):
            raise ValueError("menu")
    if not isinstance(lines, list) or not lines:
        raise ValueError("lines")
    order, qty = [], {}
    for ln in lines:
        if not isinstance(ln, list) or len(ln) != 2 or not isinstance(ln[0], str) or ln[0] not in menu or not _isint(ln[1]) or not 1 <= ln[1] <= 99:
            raise ValueError("line")
        if ln[0] not in qty:
            order.append(ln[0])
        qty[ln[0]] = qty.get(ln[0], 0) + ln[1]
    if sum(qty.values()) > 999:
        raise ValueError("too many units")
    lt = [menu[n][0] * qty[n] for n in order]
    subtotal = sum(lt)
    pct = cat = off = None
    for c in coupons:
        if not isinstance(c, str):
            raise ValueError("coupon")
        s = c.strip()
        up = s.upper()
        if _PCT.match(up):
            n = int(_PCT.match(up).group(1))
            if not 1 <= n <= 50 or pct is not None or cat is not None:
                raise ValueError("coupon")
            pct = n
        elif _OFF.match(up):
            m = int(_OFF.match(up).group(1))
            if m < 1 or off is not None:
                raise ValueError("coupon")
            off = m
        elif _CATC.match(s):
            g = _CATC.match(s)
            n = int(g.group(2))
            if not 1 <= n <= 100 or g.group(1) not in {e[2] for e in menu.values()} or pct is not None or cat is not None:
                raise ValueError("coupon")
            cat = (g.group(1), n)
        else:
            raise ValueError("coupon")
    member_disc = subtotal // 20 if member else 0
    rest = subtotal - member_disc
    p = 0
    if pct is not None:
        p = rest * pct // 100
    if cat is not None:
        catsum = sum(lt[i] for i, n in enumerate(order) if menu[n][2] == cat[0])
        p = min(catsum * cat[1] // 100, rest)
    o = min(off, rest - p) if off is not None else 0
    disc = member_disc + p + o
    alloc = [0] * len(order)
    if disc and subtotal:
        base = [disc * x // subtotal for x in lt]
        rem = [disc * x % subtotal for x in lt]
        left = disc - sum(base)
        for i in sorted(range(len(order)), key=lambda k: (-rem[k], k))[:left]:
            base[i] += 1
        alloc = base
    rows, vat = [], 0
    for i, n in enumerate(order):
        a = lt[i] - alloc[i]
        r = menu[n][1]
        v = (2 * a * r + (100 + r)) // (2 * (100 + r))
        vat += v
        rows.append([n, qty[n], lt[i], a, v])
    total = subtotal - disc
    return {"subtotal": subtotal, "discount": disc, "member_discount": member_disc, "coupon_discount": p + o, "total": total, "vat": vat,
            "net": total - vat, "lines": rows}
