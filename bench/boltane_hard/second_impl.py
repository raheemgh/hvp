"""BOLTANE-HARD second implementation, written from the spec text in units.py with a deliberately different structure (character scanners instead
of regular expressions, an own calendar instead of datetime, heap/dict based simulation). Where it disagrees with reference.py the spec is not
determinate (or one of the two is wrong). Test-support file."""
import heapq

ALL = {}


def _reg(f):
    ALL[f.__name__] = f
    return f


def _int(x):
    return type(x) is int


# ---- 1. cron_next -------------------------------------------------------------------------------------------------------------------------
def _digits(s):
    return len(s) > 0 and all(c in "0123456789" for c in s)


def _parse_field(text, lo, hi, top_is_seven=False):
    chosen = set()
    for item in text.split(","):
        if not item:
            raise ValueError
        step = 1
        core = item
        if "/" in item:
            pieces = item.split("/")
            if len(pieces) != 2 or not _digits(pieces[1]) or int(pieces[1]) == 0:
                raise ValueError
            core, step = pieces[0], int(pieces[1])
            if core != "*" and "-" not in core:
                raise ValueError
        if core == "*":
            first, last = lo, hi
        elif "-" in core:
            ends = core.split("-")
            if len(ends) != 2 or not _digits(ends[0]) or not _digits(ends[1]):
                raise ValueError
            first, last = int(ends[0]), int(ends[1])
            if first > last:
                raise ValueError
        else:
            if not _digits(core):
                raise ValueError
            first = last = int(core)
        if first < lo or last > hi or last < lo or first > hi:
            raise ValueError
        v = first
        while v <= last:
            chosen.add(v)
            v += step
    return chosen


def _leap(y):
    return y % 4 == 0 and not (y % 100 == 0 and y % 400 != 0)


def _mlen(y, m):
    if m == 2:
        return 29 if _leap(y) else 28
    return 30 if m in (4, 6, 9, 11) else 31


def _weekday(y, m, d):  # 0 = Sunday (Sakamoto)
    t = (0, 3, 2, 5, 0, 3, 5, 1, 4, 6, 2, 4)
    if m < 3:
        y -= 1
    return (y + y // 4 - y // 100 + y // 400 + t[m - 1] + d) % 7


@_reg
def cron_next(expr, after):
    if not isinstance(expr, str):
        raise ValueError
    parts = expr.split()
    if len(parts) != 5:
        raise ValueError
    mins = _parse_field(parts[0], 0, 59)
    hrs = _parse_field(parts[1], 0, 23)
    doms = _parse_field(parts[2], 1, 31)
    mons = _parse_field(parts[3], 1, 12)
    dows = {v % 7 for v in _parse_field(parts[4], 0, 7)}
    if not isinstance(after, list) or len(after) != 5 or any(not _int(v) for v in after):
        raise ValueError
    y, mo, d, h, mi = after
    if y < 1970 or y > 2099 or mo < 1 or mo > 12 or d < 1 or d > _mlen(y, mo) or h < 0 or h > 23 or mi < 0 or mi > 59:
        raise ValueError
    star_dom, star_dow = parts[2] == "*", parts[4] == "*"
    times = [(hh, mm) for hh in sorted(hrs) for mm in sorted(mins)]
    cy, cm, cd = y, mo, d
    first = True
    while cy <= 2099:
        if cm in mons:
            a = cd in doms
            b = _weekday(cy, cm, cd) in dows
            fire = (a or b) if (not star_dom and not star_dow) else (a and b)
            if fire:
                for hh, mm in times:
                    if first and (hh, mm) <= (h, mi):
                        continue
                    return [cy, cm, cd, hh, mm]
        first = False
        cd += 1
        if cd > _mlen(cy, cm):
            cd = 1
            cm += 1
            if cm > 12:
                cm = 1
                cy += 1
    return None


# ---- 2. kitchen_plan ----------------------------------------------------------------------------------------------------------------------
@_reg
def kitchen_plan(orders, stations):
    if not isinstance(stations, dict) or len(stations) == 0:
        raise ValueError
    for k, v in stations.items():
        if not isinstance(k, str) or not isinstance(v, list) or len(v) != 2:
            raise ValueError
        if not _int(v[0]) or v[0] < 1:
            raise ValueError
        if v[1] is not None and (not _int(v[1]) or v[1] < 0):
            raise ValueError
    if not isinstance(orders, list) or len(orders) == 0:
        raise ValueError
    ids = []
    for o in orders:
        if not isinstance(o, list) or len(o) != 4:
            raise ValueError
        if not isinstance(o[0], str) or o[0] in ids:
            raise ValueError
        ids.append(o[0])
        if not _int(o[1]) or o[1] < 0 or not _int(o[2]) or o[2] < 0:
            raise ValueError
        if not isinstance(o[3], list) or not o[3]:
            raise ValueError
        for it in o[3]:
            if not isinstance(it, list) or len(it) != 2 or not isinstance(it[0], str) or it[0] not in stations or not _int(it[1]) or it[1] < 1:
                raise ValueError
    state = [{"next": 0, "ready": o[1], "running": False, "dropped": False, "finish": None} for o in orders]
    free = {s: list(range(v[0])) for s, v in stations.items()}
    ends = []  # heap of (end_time, order_index, station, slot)
    clock = min(o[1] for o in orders)
    while True:
        while ends and ends[0][0] <= clock:
            end, oi, st, slot = heapq.heappop(ends)
            free[st].append(slot)
            free[st].sort()
            state[oi]["running"] = False
            state[oi]["ready"] = end
            if state[oi]["next"] == len(orders[oi][3]):
                state[oi]["finish"] = end
        for st in stations:
            while True:
                cands = []
                for oi, o in enumerate(orders):
                    s = state[oi]
                    if s["running"] or s["dropped"] or s["next"] >= len(o[3]) or s["ready"] > clock or o[3][s["next"]][0] != st:
                        continue
                    rush = 0 if o[2] - o[1] <= 10 else 1
                    cands.append(((rush, o[2], oi), oi))
                if not cands:
                    break
                close = stations[st][1]
                if close is not None and clock >= close:
                    for _, oi in cands:
                        state[oi]["dropped"] = True
                    break
                if not free[st]:
                    break
                cands.sort()
                oi = cands[0][1]
                slot = free[st].pop(0)
                dur = orders[oi][3][state[oi]["next"]][1]
                heapq.heappush(ends, (clock + dur, oi, st, slot))
                state[oi]["running"] = True
                state[oi]["next"] += 1
        pending = [e[0] for e in ends]
        for oi, o in enumerate(orders):
            s = state[oi]
            if not s["running"] and not s["dropped"] and s["next"] < len(o[3]) and s["ready"] > clock:
                pending.append(s["ready"])
        if not pending:
            break
        clock = min(pending)
    out = []
    for oi, o in enumerate(orders):
        f = state[oi]["finish"]
        out.append([o[0], f, None if f is None else max(0, f - o[2])])
    return out


# ---- 3. loyalty_ledger --------------------------------------------------------------------------------------------------------------------
@_reg
def loyalty_ledger(events, rules, at_day):
    if not isinstance(rules, dict) or sorted(rules.keys()) != ["expiry_days", "tiers", "window_days"]:
        raise ValueError
    ex, win, tiers = rules["expiry_days"], rules["window_days"], rules["tiers"]
    if not _int(ex) or ex < 1 or not _int(win) or win < 1 or not isinstance(tiers, list) or len(tiers) == 0:
        raise ValueError
    for i, t in enumerate(tiers):
        if not isinstance(t, list) or len(t) != 3 or not _int(t[0]) or t[0] < 0 or not isinstance(t[1], str) or t[1] == "" or not _int(t[2]) or t[2] < 100:
            raise ValueError
        if i == 0 and t[0] != 0:
            raise ValueError
        if i > 0 and t[0] <= tiers[i - 1][0]:
            raise ValueError
    if not isinstance(events, list) or not _int(at_day):
        raise ValueError
    prev = 0
    for e in events:
        if not isinstance(e, list) or len(e) != 3 or not _int(e[0]) or e[0] < prev or e[1] not in ("earn", "redeem") or not _int(e[2]) or e[2] < 1:
            raise ValueError
        prev = e[0]
    if at_day < prev:
        raise ValueError

    def level(day, earns):
        q = 0
        for d, a in earns:
            if d >= day - win + 1 and d <= day:
                q += a
        pick = tiers[0]
        for t in tiers:
            if t[0] <= q:
                pick = t
        return pick

    lots = []
    earns = []
    bad = []
    for idx, (d, kind, a) in enumerate(events):
        if kind == "earn":
            mult = level(d, earns)[2]
            earns.append((d, a))
            p = a * mult // 100
            if p > 0:
                lots.append({"day": d, "left": p})
        else:
            usable = [lot for lot in lots if d < lot["day"] + ex and lot["left"] > 0]
            if sum(lot["left"] for lot in usable) < a:
                bad.append(idx)
                continue
            for lot in usable:
                if a == 0:
                    break
                t = lot["left"] if lot["left"] < a else a
                lot["left"] -= t
                a -= t
    bal = sum(lot["left"] for lot in lots if at_day < lot["day"] + ex)
    gone = sum(lot["left"] for lot in lots if at_day >= lot["day"] + ex)
    return {"balance": bal, "expired": gone, "tier": level(at_day, earns)[1], "rejected": bad,
            "lots": [[lot["day"], lot["left"]] for lot in lots if at_day < lot["day"] + ex and lot["left"] > 0]}


# ---- 4. inventory_alloc -------------------------------------------------------------------------------------------------------------------
@_reg
def inventory_alloc(stock, subs, orders):
    if not isinstance(stock, dict) or len(stock) == 0:
        raise ValueError
    for k, v in stock.items():
        if not isinstance(k, str) or not _int(v) or v < 0:
            raise ValueError
    if not isinstance(subs, dict):
        raise ValueError
    for k, v in subs.items():
        if k not in stock or not isinstance(v, list):
            raise ValueError
        for i, s in enumerate(v):
            if not isinstance(s, str) or s not in stock or s == k or s in v[:i]:
                raise ValueError
    if not isinstance(orders, list):
        raise ValueError
    names = []
    for o in orders:
        if not isinstance(o, list) or len(o) != 4 or not isinstance(o[0], str) or o[0] in names:
            raise ValueError
        names.append(o[0])
        if not _int(o[1]) or not isinstance(o[3], bool) or not isinstance(o[2], list) or len(o[2]) == 0:
            raise ValueError
        for ln in o[2]:
            if not isinstance(ln, list) or len(ln) != 2 or not isinstance(ln[0], str) or ln[0] not in stock or not _int(ln[1]) or ln[1] < 1:
                raise ValueError
    real = {k: v for k, v in stock.items()}
    answers = [None] * len(orders)
    queue = sorted(enumerate(orders), key=lambda p: (-p[1][1], p[0]))
    for pos, (oid, _pr, lines, partial) in queue:
        work = dict(real)
        taken = {}
        missing = False
        for sku, qty in lines:
            left = qty
            for src in [sku] + list(subs.get(sku, [])):
                if left <= 0:
                    break
                got = min(left, work[src])
                if got > 0:
                    work[src] -= got
                    taken[src] = taken.get(src, 0) + got
                    left -= got
            if left > 0:
                missing = True
        if missing and (not partial or sum(taken.values()) == 0):
            answers[pos] = [oid, "rejected", []]
            continue
        real = work
        answers[pos] = [oid, "partial" if missing else "filled", [[k, v] for k, v in taken.items()]]
    return {"orders": answers, "stock": real}


# ---- 5. a1_range --------------------------------------------------------------------------------------------------------------------------
def _letters_ok(t):
    return 1 <= len(t) <= 3 and all(("a" <= c <= "z") or ("A" <= c <= "Z") for c in t)


def _endpoint(tok):
    """-> (kind, col, row) with kind in cell/col/row, or None."""
    t = tok
    col = ""
    row = ""
    i = 0
    if i < len(t) and t[i] == "$":
        i += 1
    while i < len(t) and (("a" <= t[i] <= "z") or ("A" <= t[i] <= "Z")):
        col += t[i]
        i += 1
    if i < len(t) and t[i] == "$":
        i += 1
    while i < len(t) and t[i] in "0123456789":
        row += t[i]
        i += 1
    if i != len(t):
        return None
    if col and not _letters_ok(col):
        return None
    if row and (row[0] == "0"):
        return None
    if not col and not row:
        return None
    if tok.startswith("$") and not col:
        # "$" before digits only: "$7" is a ROW endpoint; the second '$' rule below handles "$$"
        pass
    n = 0
    for c in col.upper():
        n = n * 26 + ord(c) - 64
    if col and row:
        return ("cell", n, int(row))
    if col:
        return ("col", n, None)
    return ("row", None, int(row))


@_reg
def a1_range(ref, max_rows, max_cols):
    if not isinstance(ref, str) or not _int(max_rows) or max_rows < 1 or not _int(max_cols) or max_cols < 1:
        raise ValueError
    sheet = None
    body = ref
    if ref[:1] == "'":
        j = 1
        name = []
        closed = False
        while j < len(ref):
            if ref[j] == "'":
                if j + 1 < len(ref) and ref[j + 1] == "'":
                    name.append("'")
                    j += 2
                    continue
                closed = True
                break
            name.append(ref[j])
            j += 1
        if not closed or not name or ref[j + 1:j + 2] != "!":
            raise ValueError
        sheet = "".join(name)
        body = ref[j + 2:]
    elif "!" in ref:
        cut = ref.index("!")
        nm = ref[:cut]
        if not nm or nm[0] in "0123456789" or any(not (c.isascii() and (c.isalnum() or c == "_")) for c in nm):
            raise ValueError
        sheet = nm
        body = ref[cut + 1:]
    toks = body.split(":")
    if len(toks) > 2:
        raise ValueError
    eps = [_endpoint(t) for t in toks]
    if any(e is None for e in eps):
        raise ValueError
    for _kind, c, r in eps:
        if (c is not None and c > max_cols) or (r is not None and r > max_rows):
            raise ValueError
    kinds = [e[0] for e in eps]
    if kinds == ["cell"]:
        _, c, r = eps[0]
        return [sheet, r, c, r, c]
    if kinds == ["cell", "cell"]:
        (_, c1, r1), (_, c2, r2) = eps
        return [sheet, min(r1, r2), min(c1, c2), max(r1, r2), max(c1, c2)]
    if kinds == ["col", "col"]:
        cs = sorted([eps[0][1], eps[1][1]])
        return [sheet, 1, cs[0], max_rows, cs[1]]
    if kinds == ["row", "row"]:
        rs = sorted([eps[0][2], eps[1][2]])
        return [sheet, rs[0], 1, rs[1], max_cols]
    if kinds == ["cell", "col"]:
        cs = sorted([eps[0][1], eps[1][1]])
        return [sheet, eps[0][2], cs[0], max_rows, cs[1]]
    raise ValueError


# ---- 6. quote_v2 --------------------------------------------------------------------------------------------------------------------------
@_reg
def quote_v2(lines, menu, coupons, member):
    if not isinstance(menu, dict) or len(menu) == 0 or not isinstance(member, bool) or not isinstance(coupons, list) or len(coupons) > 2:
        raise ValueError
    cats = set()
    for k, v in menu.items():
        if not isinstance(k, str) or not isinstance(v, list) or len(v) != 3:
            raise ValueError
        if not _int(v[0]) or v[0] < 0 or not _int(v[1]) or v[1] not in (0, 5, 15, 20) or not isinstance(v[2], str) or v[2] == "" or ":" in v[2]:
            raise ValueError
        cats.add(v[2])
    if not isinstance(lines, list) or len(lines) == 0:
        raise ValueError
    names, qtys = [], []
    for ln in lines:
        if not isinstance(ln, list) or len(ln) != 2 or not isinstance(ln[0], str) or ln[0] not in menu or not _int(ln[1]) or ln[1] < 1 or ln[1] > 99:
            raise ValueError
        if ln[0] in names:
            qtys[names.index(ln[0])] += ln[1]
        else:
            names.append(ln[0])
            qtys.append(ln[1])
    if sum(qtys) > 999:
        raise ValueError
    totals = [menu[n][0] * q for n, q in zip(names, qtys, strict=True)]
    subtotal = sum(totals)
    pct = None
    catc = None
    off = None
    for raw in coupons:
        if not isinstance(raw, str):
            raise ValueError
        c = raw.strip()
        u = c.upper()
        if u.startswith("PCT") and _digits(u[3:]) and len(u[3:]) <= 2:
            n = int(u[3:])
            if n < 1 or n > 50 or pct is not None or catc is not None:
                raise ValueError
            pct = n
        elif u.startswith("OFF") and _digits(u[3:]):
            m = int(u[3:])
            if m < 1 or off is not None:
                raise ValueError
            off = m
        elif u.startswith("CAT:"):
            bits = c[4:].split(":")
            if len(bits) != 2 or bits[0] == "" or not _digits(bits[1]) or len(bits[1]) > 3:
                raise ValueError
            n = int(bits[1])
            if n < 1 or n > 100 or bits[0] not in cats or pct is not None or catc is not None:
                raise ValueError
            catc = (bits[0], n)
        else:
            raise ValueError
    md = subtotal // 20 if member else 0
    rest = subtotal - md
    pd = 0
    if pct is not None:
        pd = rest * pct // 100
    if catc is not None:
        base = sum(t for n, t in zip(names, totals, strict=True) if menu[n][2] == catc[0])
        pd = min(base * catc[1] // 100, rest)
    od = 0 if off is None else min(off, rest - pd)
    disc = md + pd + od
    share = [0] * len(names)
    if disc > 0 and subtotal > 0:
        share = [disc * t // subtotal for t in totals]
        missing = disc - sum(share)
        order = sorted(range(len(names)), key=lambda i: (-((disc * totals[i]) % subtotal), i))
        for i in order[:missing]:
            share[i] += 1
    rows = []
    vat = 0
    for i, n in enumerate(names):
        a = totals[i] - share[i]
        r = menu[n][1]
        num = a * r
        den = 100 + r
        v = num // den
        if 2 * (num - v * den) >= den:
            v += 1
        vat += v
        rows.append([n, qtys[i], totals[i], a, v])
    tot = subtotal - disc
    return {"subtotal": subtotal, "discount": disc, "member_discount": md, "coupon_discount": pd + od, "total": tot, "vat": vat, "net": tot - vat,
            "lines": rows}
