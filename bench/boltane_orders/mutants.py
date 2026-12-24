"""Mutation check for the hidden suites. Each mutant is reference.py with ONE realistic bug injected (a source patch). The hidden suite of its
function must disagree with the reference on at least one input, otherwise the suite has no teeth against that bug. Test-support file."""
import os

_HERE = os.path.dirname(os.path.abspath(__file__))
_SRC = open(os.path.join(_HERE, "reference.py"), encoding="utf-8").read()

# (function under test, mutant name, old snippet, new snippet)  -- the snippet must occur exactly once in reference.py
PATCHES = [
    ("normalize_digits", "no_extended_digits", '_DIGITS.update({c: str(i) for i, c in enumerate("۰۱۲۳۴۵۶۷۸۹")})', "pass"),
    ("normalize_digits", "keeps_thousands_sep", "        elif ch == \"٬\":\n            continue\n", ""),
    ("normalize_digits", "comma_for_decimal", 'out.append(".")', 'out.append(",")'),
    ("parse_item_line", "keeps_lone_marker", "if plain and rest and rest[0] in MARK:", "if False:"),
    ("parse_item_line", "keeps_lone_marker_suffix", "if plain and rest and rest[-1] in MARK:", "if False:"),
    ("parse_item_line", "max_qty_100", "if not 1 <= n <= 99:", "if not 1 <= n <= 100:"),
    ("parse_item_line", "no_lowercase", '" ".join(rest).lower()', '" ".join(rest)'),
    ("parse_item_line", "no_arabic_digits", "toks = _ascii_digits(line).split()", "toks = line.split()"),
    ("parse_item_line", "marker_x_only", 'MARK = ("x", "X", "×")', 'MARK = ("x", "X")'),
    ("price_cart", "vat_floor", "vat = (2 * total * vat_percent + (100 + vat_percent)) // (2 * (100 + vat_percent))", "vat = total * vat_percent // (100 + vat_percent)"),
    ("price_cart", "vat_half_even", "vat = (2 * total * vat_percent + (100 + vat_percent)) // (2 * (100 + vat_percent))", "vat = round(total * vat_percent / (100 + vat_percent))"),
    ("price_cart", "pct_rounds_nearest", "discount = subtotal * n // 100", "discount = (subtotal * n + 50) // 100"),
    ("price_cart", "off_not_capped", "discount = min(int(up[3:]), subtotal)", "discount = int(up[3:])"),
    ("price_cart", "bogo_ceil", "discount = (qty.get(item, 0) // 2) * prices[item]", "discount = ((qty.get(item, 0) + 1) // 2) * prices[item]"),
    ("price_cart", "bogo_case_insensitive", "item = c[5:]", "item = c[5:].lower()"),
    ("price_cart", "pct_100_rejected", "if not 1 <= n <= 100:", "if not 1 <= n < 100:"),
    ("price_cart", "no_merge", "qty[name] = qty.get(name, 0) + q", "qty[name + str(len(qty))] = q; prices = dict(prices, **{name + str(len(qty) - 1): prices[name]})"),
    ("delivery_fee", "free_strictly_greater", "if subtotal >= (15000 if surge else 10000):", "if subtotal > (15000 if surge else 10000):"),
    ("delivery_fee", "free_same_threshold", "if subtotal >= (15000 if surge else 10000):", "if subtotal >= 10000:"),
    ("delivery_fee", "surge_nearest", "fee = (fee * 12 + 499) // 500 * 50", "fee = (fee * 12 + 250) // 500 * 50"),
    ("delivery_fee", "surge_no_rounding", "fee = (fee * 12 + 499) // 500 * 50", "fee = fee * 12 // 10"),
    ("delivery_fee", "cap_before_surge", "    surge = hour in SURGE_HOURS\n    if surge:\n        fee = (fee * 12 + 499) // 500 * 50\n    if is_member:\n        fee = min(fee, 700)\n",
     "    surge = hour in SURGE_HOURS\n    if is_member:\n        fee = min(fee, 700)\n    if surge:\n        fee = (fee * 12 + 499) // 500 * 50\n"),
    ("delivery_fee", "band_2_exclusive", "if distance_km <= 2:", "if distance_km < 2:"),
    ("delivery_fee", "band_10_exclusive", "elif distance_km <= 10:", "elif distance_km < 10:"),
    ("delivery_fee", "surge_hours_12_14", "SURGE_HOURS = (12, 13, 19, 20, 21)", "SURGE_HOURS = (12, 13, 14, 19, 20, 21)"),
    ("delivery_fee", "bool_hour_ok", "not _is_int(subtotal) or subtotal < 0 or not _is_int(hour)", "not _is_int(subtotal) or subtotal < 0 or not isinstance(hour, int)"),
    ("is_open", "no_spill", "    for o, c in hours.get(str((weekday - 1) % 7), []):\n        if c <= o and minute < c:\n            return True\n", ""),
    ("is_open", "close_inclusive", "if o <= minute < c:", "if o <= minute <= c:"),
    ("is_open", "sunday_no_wrap", "hours.get(str((weekday - 1) % 7), [])", "hours.get(str(weekday - 1), [])"),
    ("is_open", "equal_span_empty", "        elif minute >= o:\n            return True\n", "        elif c < o and minute >= o:\n            return True\n"),
    ("is_open", "validates_only_asked_day", "    for k, spans in hours.items():\n        if k not in", "    for k, spans in {k: v for k, v in hours.items() if k == '0'}.items():\n        if k not in"),
    ("is_open", "spill_ignores_close_zero_case", "if c <= o and minute < c:", "if c < o and minute < c:"),
    ("next_open", "skips_current_minute", "for t in range(7 * 1440):", "for t in range(1, 7 * 1440):"),
    ("next_open", "searches_six_days", "for t in range(7 * 1440):", "for t in range(6 * 1440):"),
    ("next_open", "off_by_one_horizon", "for t in range(7 * 1440):", "for t in range(7 * 1440 - 1):"),
    ("next_open", "no_weekday_wrap", "w = (weekday + (minute + t) // 1440) % 7", "w = (weekday + (minute + t) // 1440)"),
    ("merge_slots", "gap_strict", "if out and s - out[-1][1] <= min_gap:", "if out and s - out[-1][1] < min_gap:"),
    ("merge_slots", "end_not_max", "out[-1][1] = max(out[-1][1], e)", "out[-1][1] = e"),
    ("merge_slots", "no_sort", "for s, e in sorted(slots):", "for s, e in slots:"),
    ("merge_slots", "only_overlap", "if out and s - out[-1][1] <= min_gap:", "if out and s < out[-1][1]:"),
    ("dedupe_events", "window_strict", "if eid in last and abs(t - last[eid]) <= window:", "if eid in last and abs(t - last[eid]) < window:"),
    ("dedupe_events", "forward_only", "if eid in last and abs(t - last[eid]) <= window:", "if eid in last and 0 <= t - last[eid] <= window:"),
    ("dedupe_events", "remember_dropped", "        if eid in last and abs(t - last[eid]) <= window:\n            continue\n",
     "        if eid in last and abs(t - last[eid]) <= window:\n            last[eid] = t\n            continue\n"),
    ("loyalty_points", "window_90_inclusive", "if 0 <= today - day <= 89:", "if 0 <= today - day <= 90:"),
    ("loyalty_points", "bonus_strict", "(50 if amount >= 20000 else 0)", "(50 if amount > 20000 else 0)"),
    ("loyalty_points", "bronze_to_4", 'if n <= 3 else', 'if n <= 4 else'),
    ("loyalty_points", "tier_bronze_to_2", 'if n <= 3 else', 'if n <= 2 else'),
    ("loyalty_points", "mult_rounds_up", "return [base * mult // 100, tier]", "return [-(-base * mult // 100), tier]"),
    ("loyalty_points", "counts_future", "if 0 <= today - day <= 89:", "if today - day <= 89:"),
    ("loyalty_points", "gold_from_11", "(\"silver\", 150) if n <= 9 else (\"gold\", 200)", "(\"silver\", 150) if n <= 10 else (\"gold\", 200)"),
    ("schedule_slots", "sorts_orders", "    for o in orders:\n        if not isinstance(o, list) or len(o) != 2 or not isinstance(o[0], str) or not _is_int(o[1]) or o[1] < 0:\n            raise ValueError(\"bad order\")\n        oid, ready = o\n",
     "    for o in sorted(orders, key=lambda x: x[1] if isinstance(x, list) and len(x) == 2 and _is_int(x[1]) else 0):\n        if not isinstance(o, list) or len(o) != 2 or not isinstance(o[0], str) or not _is_int(o[1]) or o[1] < 0:\n            raise ValueError(\"bad order\")\n        oid, ready = o\n"),
    ("schedule_slots", "floor_instead_of_ceil", "s = -(-ready // slot_minutes) * slot_minutes", "s = (ready // slot_minutes) * slot_minutes"),
    ("schedule_slots", "capacity_off_by_one", "while used.get(s, 0) >= capacity:", "while used.get(s, 0) > capacity:"),
    ("schedule_slots", "exact_multiple_pushed", "s = -(-ready // slot_minutes) * slot_minutes", "s = (ready // slot_minutes + 1) * slot_minutes"),
    ("quote_order", "fee_on_subtotal", "fee = delivery_fee(distance_km, priced[\"total\"], hour, is_member)", "fee = delivery_fee(distance_km, priced[\"subtotal\"], hour, is_member)"),
    ("quote_order", "line_numbers_skip_blanks", "    for idx, raw in enumerate(lines, start=1):\n        if not raw.strip():\n            continue\n",
     "    idx = 0\n    for raw in lines:\n        if not raw.strip():\n            continue\n        idx += 1\n"),
    ("quote_order", "range_before_coupon", "    try:\n        priced = price_cart(parsed, menu, coupon, VAT)\n    except ValueError:\n        return {\"ok\": False, \"error\": \"bad_coupon\"}\n    if distance_km > 10:\n        return {\"ok\": False, \"error\": \"out_of_range\"}\n",
     "    if distance_km > 10:\n        return {\"ok\": False, \"error\": \"out_of_range\"}\n    try:\n        priced = price_cart(parsed, menu, coupon, VAT)\n    except ValueError:\n        return {\"ok\": False, \"error\": \"bad_coupon\"}\n"),
    ("quote_order", "items_unsorted", "for n, q in sorted(merged.items())]", "for n, q in merged.items()]"),
    ("quote_order", "vat_on_delivery", "\"vat\": priced[\"vat\"],", "\"vat\": priced[\"vat\"] + fee * VAT // (100 + VAT),"),
    ("quote_order", "empty_checked_late", "    if not any_line:\n        return {\"ok\": False, \"error\": \"empty\"}\n", ""),
    ("quote_order", "vat_20", "VAT = 15", "VAT = 20"),
    ("quote_order", "total_due_without_fee", "\"total_due\": priced[\"total\"] + fee}", "\"total_due\": priced[\"total\"]}"),
]


def build(fn, name):
    """-> the mutated function object"""
    for f, n, old, new in PATCHES:
        if f == fn and n == name:
            assert _SRC.count(old) == 1, (f, n, old[:50], _SRC.count(old))
            ns = {"__name__": "mutant_" + name}
            exec(compile(_SRC.replace(old, new), f"<mutant {f}:{n}>", "exec"), ns)  # noqa: S102 - test support only
            return ns[fn]
    raise KeyError((fn, name))


def all_mutants():
    return [(f, n) for f, n, _, _ in PATCHES]
