"""Mutation check for the BOLTANE-HARD hidden suites. Each mutant is reference.py with ONE realistic bug injected (a source patch). The hidden suite of
its function must disagree with the reference on at least one input, otherwise the suite has no teeth against that bug. Test-support file."""
import os

_HERE = os.path.dirname(os.path.abspath(__file__))
_SRC = open(os.path.join(_HERE, "reference.py"), encoding="utf-8").read()

# (function under test, mutant name, old snippet, new snippet)  -- the snippet must occur exactly once in reference.py
PATCHES = [
    ("cron_next", "or_rule_always_and", "if (dom_ok or dow_ok) if both else (dom_ok and dow_ok):", "if dom_ok and dow_ok:"),
    ("cron_next", "star_prefix_counts_as_unrestricted", 'both = fields[2] != "*" and fields[4] != "*"',
     'both = not fields[2].startswith("*") and not fields[4].startswith("*")'),
    ("cron_next", "inclusive_after", "if first and (hh, mm) <= (h, mi):", "if first and (hh, mm) < (h, mi):"),
    ("cron_next", "seven_is_not_sunday", "dows = {v % 7 for v in sets[4]}", "dows = set(sets[4])"),
    ("cron_next", "step_aligned_to_zero", "out.update(range(a, b + 1, step or 1))", "out.update(v for v in range(0, b + 1) if v % (step or 1) == 0 and v >= a)"),
    ("cron_next", "century_not_leap_but_2000", "29 if (y % 4 == 0 and (y % 100 != 0 or y % 400 == 0)) else 28", "29 if (y % 4 == 0 and y % 100 != 0) else 28"),
    ("cron_next", "horizon_2100", "last = datetime.date(2099, 12, 31)", "last = datetime.date(2100, 12, 31)"),
    ("cron_next", "dow_range_end_7_rejected", "_LIMITS = ((0, 59), (0, 23), (1, 31), (1, 12), (0, 7))", "_LIMITS = ((0, 59), (0, 23), (1, 31), (1, 12), (0, 6))"),
    ("kitchen_plan", "no_rush_rule", "0 if orders[k][2] - orders[k][1] <= 10 else 1", "1"),
    ("kitchen_plan", "rush_strict", "orders[k][2] - orders[k][1] <= 10", "orders[k][2] - orders[k][1] < 10"),
    ("kitchen_plan", "key_ignores_due", "key=lambda k: (0 if orders[k][2] - orders[k][1] <= 10 else 1, orders[k][2], k)",
     "key=lambda k: (0 if orders[k][2] - orders[k][1] <= 10 else 1, k)"),
    ("kitchen_plan", "close_inclusive", "if close is not None and t >= close:", "if close is not None and t > close:"),
    ("kitchen_plan", "close_ignored", "if close is not None and t >= close:", "if False:"),
    ("kitchen_plan", "items_run_in_parallel", "ready = [oi for oi in range(n) if not active[oi] and not dropped[oi]", "ready = [oi for oi in range(n) if not dropped[oi]"),
    ("kitchen_plan", "late_can_be_negative", "max(0, finish[i] - o[2])", "finish[i] - o[2]"),
    ("kitchen_plan", "placed_ignored", "ready_at = [o[1] for o in orders]", "ready_at = [0 for o in orders]"),
    ("kitchen_plan", "next_item_one_minute_late", "ready_at[oi] = run[0]", "ready_at[oi] = run[0] + 1"),
    ("loyalty_ledger", "window_exclusive_start", "day - window + 1 <= d <= day", "day - window <= d <= day"),
    ("loyalty_ledger", "tier_after_adding_event", "pts = amount * tier_at(d)[2] // 100\n            earns.append((d, amount))",
     "earns.append((d, amount))\n            pts = amount * tier_at(d)[2] // 100"),
    ("loyalty_ledger", "expiry_inclusive", "lot[0] + expiry > d and lot[1] > 0", "lot[0] + expiry >= d and lot[1] > 0"),
    ("loyalty_ledger", "lifo_redeem", "            for lot in valid:\n", "            for lot in reversed(valid):\n"),
    ("loyalty_ledger", "partial_redeem_allowed", "if sum(lot[1] for lot in valid) < amount:", "if sum(lot[1] for lot in valid) <= 0:"),
    ("loyalty_ledger", "tier_counts_multiplied_points", "earns.append((d, amount))", "earns.append((d, pts))"),
    ("loyalty_ledger", "expired_boundary", 'sum(lot[1] for lot in lots if lot[0] + expiry <= at_day)', 'sum(lot[1] for lot in lots if lot[0] + expiry < at_day)'),
    ("loyalty_ledger", "points_rounded_not_floored", "pts = amount * tier_at(d)[2] // 100", "pts = round(amount * tier_at(d)[2] / 100)"),
    ("loyalty_ledger", "tier_threshold_strict", "if q >= t[0]:", "if q > t[0]:"),
    ("inventory_alloc", "no_rollback_on_reject", 'result[i] = [oid, "rejected", []]', 'stock = local\n            result[i] = [oid, "rejected", []]'),
    ("inventory_alloc", "partial_with_nothing_taken", "if short and (not partial or not alloc):", "if short and not partial:"),
    ("inventory_alloc", "priority_ascending", "key=lambda k: (-orders[k][1], k)", "key=lambda k: (orders[k][1], k)"),
    ("inventory_alloc", "ties_reversed", "key=lambda k: (-orders[k][1], k)", "key=lambda k: (-orders[k][1], -k)"),
    ("inventory_alloc", "substitutes_transitive", "for cand in [sku, *subs.get(sku, [])]:",
     "for cand in [sku, *subs.get(sku, []), *[x for s in subs.get(sku, []) for x in subs.get(s, [])]]:"),
    ("inventory_alloc", "line_does_not_reduce_working_stock", "local[cand] -= take", "pass"),
    ("inventory_alloc", "allocation_sorted_by_sku", "[[k, v] for k, v in alloc.items()]", "[[k, v] for k, v in sorted(alloc.items())]"),
    ("inventory_alloc", "output_in_priority_order", '"orders": [result[i] for i in range(len(orders))]',
     '"orders": [result[i] for i in sorted(result, key=lambda k: (-orders[k][1], k))]'),
    ("a1_range", "cells_not_normalised", "return [sheet, min(r1, r2), min(c1, c2), max(r1, r2), max(c1, c2)]", "return [sheet, r1, c1, r2, c2]"),
    ("a1_range", "dollar_not_accepted", '_CELL = re.compile(r"\\$?([A-Za-z]{1,3})\\$?([1-9][0-9]*)\\Z")', '_CELL = re.compile(r"([A-Za-z]{1,3})([1-9][0-9]*)\\Z")'),
    ("a1_range", "leading_zero_row_accepted", '_ROWONLY = re.compile(r"\\$?([1-9][0-9]*)\\Z")', '_ROWONLY = re.compile(r"\\$?([0-9]+)\\Z")'),
    ("a1_range", "column_limit_exclusive", "if (c is not None and c > max_cols) or (r is not None and r > max_rows):",
     "if (c is not None and c >= max_cols) or (r is not None and r > max_rows):"),
    ("a1_range", "open_cell_col_ends_at_first_row", "return [sheet, kinds[0][2], min(kinds[0][1], kinds[1][1]), max_rows, max(kinds[0][1], kinds[1][1])]",
     "return [sheet, kinds[0][2], min(kinds[0][1], kinds[1][1]), kinds[0][2], max(kinds[0][1], kinds[1][1])]"),
    ("a1_range", "unquoted_sheet_may_start_with_digit", '_SHEET = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\\Z")', '_SHEET = re.compile(r"[A-Za-z0-9_]+\\Z")'),
    ("a1_range", "doubled_quote_kept_doubled", "buf.append(\"'\")\n                    i += 2", "buf.append(\"''\")\n                    i += 2"),
    ("a1_range", "rows_not_ordered", "return [sheet, min(kinds[0][2], kinds[1][2]), 1, max(kinds[0][2], kinds[1][2]), max_cols]",
     "return [sheet, kinds[0][2], 1, kinds[1][2], max_cols]"),
    ("a1_range", "lowercase_columns_garbled", "for ch in letters.upper():", "for ch in letters:"),
    ("quote_v2", "member_rounds_up", "member_disc = subtotal // 20 if member else 0", "member_disc = (subtotal * 5 + 99) // 100 if member else 0"),
    ("quote_v2", "pct_on_subtotal", "p = rest * pct // 100", "p = subtotal * pct // 100"),
    ("quote_v2", "off_ignores_percentage", "o = min(off, rest - p) if off is not None else 0", "o = min(off, rest) if off is not None else 0"),
    ("quote_v2", "cat_not_capped", "p = min(catsum * cat[1] // 100, rest)", "p = catsum * cat[1] // 100"),
    ("quote_v2", "remainders_to_first_lines", "for i in sorted(range(len(order)), key=lambda k: (-rem[k], k))[:left]:", "for i in range(left):"),
    ("quote_v2", "remainder_ties_to_later_line", "key=lambda k: (-rem[k], k)", "key=lambda k: (-rem[k], -k)"),
    ("quote_v2", "vat_floor", "v = (2 * a * r + (100 + r)) // (2 * (100 + r))", "v = a * r // (100 + r)"),
    ("quote_v2", "vat_half_even", "v = (2 * a * r + (100 + r)) // (2 * (100 + r))", "v = round(a * r / (100 + r))"),
    ("quote_v2", "category_case_insensitive", "g.group(1) not in {e[2] for e in menu.values()}", "g.group(1).lower() not in {e[2].lower() for e in menu.values()}"),
    ("quote_v2", "unit_cap_1000", "if sum(qty.values()) > 999:", "if sum(qty.values()) > 1000:"),
    ("quote_v2", "keyword_case_sensitive", "up = s.upper()", "up = s"),
    ("quote_v2", "coupon_not_stripped", "s = c.strip()", "s = c"),
    ("quote_v2", "two_percentage_coupons_allowed", "if not 1 <= n <= 50 or pct is not None or cat is not None:", "if not 1 <= n <= 50:"),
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
