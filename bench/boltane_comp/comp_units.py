"""BOLTANE-COMP: six COMPOSITE functions (each built from 3 to 5 BOLTANE-ORDERS functions plus new interacting rules).

Everything a pack needs, in one place: specs, params, golden examples (visible to every model), edge cases and seeded generators (hidden suites, never shown), the cases
the v1.1 policy excludes (not determined by the text), mutants (what a hidden suite must catch) and the decomposition of each composite into sub-functions and a glue.
The original pack bench/boltane_orders is only READ (its rule texts are reused verbatim); nothing in it is modified.
"""
import importlib.util
import os
import random
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
BENCH = os.path.dirname(HERE)
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import comp_reference as R  # noqa: E402


def _orders():
    """The original orders pack, loaded under private module names so that nothing clashes with this pack's own modules."""
    d = os.path.join(BENCH, "boltane_orders")

    def load(name, fname):
        spec = importlib.util.spec_from_file_location(name, os.path.join(d, fname))
        mod = importlib.util.module_from_spec(spec)
        sys.modules[name] = mod
        spec.loader.exec_module(mod)
        return mod
    saved = sys.modules.get("reference")
    sys.modules["reference"] = load("orders_reference", "reference.py")
    try:
        return load("orders_units", "units.py")
    finally:
        if saved is None:
            sys.modules.pop("reference", None)
        else:
            sys.modules["reference"] = saved


OU = _orders()
MENU, PRICES, NAMES = OU.MENU, OU.PRICES, OU.NAMES
ALLOWED_IMPORTS = OU.ALLOWED_IMPORTS
ORDER = ["quote_v3", "intake_batch", "accept_order", "slot_plan", "refund_quote", "hours_report"]
DIFFICULTY = {fn: 0.9 for fn in ORDER}
PARAMS = {
    "quote_v3": ["text", "menu", "coupon", "distance_km", "hour", "is_member", "orders", "today", "redeem"],
    "intake_batch": ["events", "window", "menu"],
    "accept_order": ["hours", "weekday", "minute", "distance_km", "subtotal", "is_member"],
    "slot_plan": ["orders", "slot_minutes", "capacity", "min_gap", "dup_window"],
    "refund_quote": ["lines", "prices", "coupon", "distance_km", "hour", "is_member", "returned", "delivered"],
    "hours_report": ["hours", "weekday", "minute"],
}
# which original functions each composite is built from, and which are modified copies living in this pack
SUBS = {
    "quote_v3": ["normalize_digits", "parse_item_line", "price_cart", "delivery_fee_m", "loyalty_points"],
    "intake_batch": ["dedupe_events", "normalize_digits", "parse_item_line", "price_cart"],
    "accept_order": ["is_open", "next_open", "delivery_fee"],
    "slot_plan": ["dedupe_events", "schedule_slots", "merge_slots"],
    "refund_quote": ["price_cart", "delivery_fee", "loyalty_points"],
    "hours_report": ["is_open", "next_open", "merge_slots"],
}
MODIFIED_SUBS = ("delivery_fee_m",)

# ------------------------------------------------------------------------------------------------------------------------------ specs
COMMON = ("All money values are ints in minor units. Everywhere an int is expected a bool is NOT accepted. Argument errors raise ValueError (never another exception "
          "type); business problems are returned as described below. The rules of the functions this one is built from are given verbatim after the steps; the NEW RULES "
          "below are in addition to them and win wherever they overlap.")


def _block(title, text):
    return f"{title}\n{text}"


def _spec_quote_v3():
    steps = f"""quote_v3(text, menu, coupon, distance_km, hour, is_member, orders, today, redeem) prices a WhatsApp order with loyalty redemption.
{COMMON}

Argument errors (ValueError), checked before anything else: text is not a str; menu is not a dict; distance_km, hour or is_member invalid as in the delivery rules (but a distance over 10 km is NOT an argument error here: it is the problem out_of_range below); redeem is not a bool; orders or today invalid as in the loyalty rules (checked even when redeem is False).

Steps, in this exact order:
1. points = the first element of loyalty_points(orders, today) (the tier multiplier is included).
2. Remove every "\\r" from text, split on "\\n" and number the lines from 1. A line that is empty or only whitespace is skipped (it keeps its number). Every other line is parsed by the order-line rules. The first line that does not parse returns {{"ok": False, "error": "bad_line", "line": n}}; the first parsed name that is not a key of menu returns {{"ok": False, "error": "unknown_item", "item": name}}. When there is no non-blank line return {{"ok": False, "error": "empty"}}.
3. NEW RULE A (coupon digits): when coupon is a str, every Arabic-Indic digit in it is replaced by its ASCII digit (the digit rules of normalize_digits) before the cart rules see it. The cart is then priced by the cart rules with vat_percent 15. Any cart error (a bad coupon, a coupon that is neither a str nor None) returns {{"ok": False, "error": "bad_coupon"}}.
4. When distance_km > 10 return {{"ok": False, "error": "out_of_range"}}.
5. NEW RULE B (redemption): redeemed = min(points, 20% of the cart total after the coupon, rounded down) when redeem is True, else 0. total = cart total - redeemed. The "vat" of the result is the VAT contained in THIS reduced total (the cart VAT rule applied to total).
6. NEW RULE C (member delivery thresholds): delivery is the delivery fee of the delivery rules computed with subtotal = total (the reduced total, not the cart subtotal) and the given hour, EXCEPT that the free-delivery thresholds of a MEMBER are 8000 (12000 during surge hours); a non-member keeps 10000 (15000 during surge hours). Everything else of the delivery rules (base fee, surge, the member cap) is unchanged.
7. NEW RULE D (cash rounding): exact = total + delivery; total_due is exact rounded to the nearest multiple of 50, an exact half (a remainder of 25) rounding UP; rounding = total_due - exact (it can be negative). The "vat" is not recomputed.
Return {{"ok": True, "items": ..., "subtotal": <cart subtotal before the coupon>, "discount": <coupon discount>, "redeemed": ..., "vat": ..., "delivery": ..., "rounding": ..., "total_due": ..., "points_left": points - redeemed}} where items has one entry [name, qty, line_total] per distinct name, sorted by name, qty summed over its lines, line_total = menu price * qty (before any coupon)."""
    return "\n\n".join([steps, _block("Rules of the order line (verbatim):", OU.PARSE_RULES), _block("Rules of the cart (verbatim):", OU.PRICE_RULES),
                        _block("Rules of delivery (verbatim; NEW RULE C changes its free-delivery thresholds for members):", OU.FEE_RULES),
                        _block("Rules of loyalty_points (verbatim):", OU.SPEC["loyalty_points"]), _block("Rules of normalize_digits (verbatim):", OU.SPEC["normalize_digits"])])


def _spec_intake_batch():
    steps = f"""intake_batch(events, window, menu) prices a batch of incoming WhatsApp messages. events is a list of [id, t, text] (id a str, t an int, text a str); window is an int >= 0; menu is a dict.
{COMMON}

Argument errors (ValueError), checked before anything else: events is not a list, window is not an int >= 0, menu is not a dict, or an event is not a list of exactly 3 items [str, int, str].

Steps, in this exact order:
1. NEW RULE A (ids): the key of an event is its id with Arabic-Indic digits replaced by ASCII digits (the digit rules of normalize_digits), then stripped of surrounding whitespace, then lower-cased. Duplicates are detected on the KEY: apply the rules of dedupe_events to the list of [key, t] of all events with the same window. "kept" is the list of indexes it keeps (ascending); every other index is "dropped" (ascending).
2. Each kept event is read, in kept order. Its text: remove every "\\r", split on "\\n", number the lines from 1; blank lines are skipped (they keep their number). For every other line: (a) NEW RULE B (coupon line): after replacing Arabic-Indic digits by ASCII digits and stripping, a line whose first 7 characters equal "coupon:" ignoring case is a coupon line; the rest of the line, stripped, is the coupon of the event (it may be empty); it is not an item. A second coupon line in the same event is a problem: status bad_line with that line number. (b) Otherwise the line is parsed by the order-line rules: a line that does not parse is a problem (bad_line, its line number); a parsed name that is not a key of menu is a problem (unknown_item, that item). The first problem found reading from the top ends the reading of this event (later lines are not looked at).
3. With no problem and no item line the status is empty. With no problem and items, the items are priced by the cart rules with vat_percent 15 and the coupon found (None when there is no coupon line): a cart error gives the status bad_coupon (an empty coupon text is a bad coupon); otherwise the status is ok.
4. The result of an event is {{"index": i, "id": <the id exactly as received>, "status": ...}} plus "line" (bad_line), "item" (unknown_item) or, for ok, "total" and "vat" of the cart. results lists the kept events in kept order; grand_total is the sum of "total" over the events with status ok and ok_count their number.
Return {{"results": ..., "dropped": ..., "grand_total": ..., "ok_count": ...}}."""
    return "\n\n".join([steps, _block("Rules of the order line (verbatim):", OU.PARSE_RULES), _block("Rules of the cart (verbatim):", OU.PRICE_RULES),
                        _block("Rules of dedupe_events (verbatim):", OU.SPEC["dedupe_events"]), _block("Rules of normalize_digits (verbatim):", OU.SPEC["normalize_digits"])])


def _spec_accept_order():
    steps = f"""accept_order(hours, weekday, minute, distance_km, subtotal, is_member) decides when an order placed at (weekday, minute) is served and what its delivery costs.
{COMMON}

Argument errors (ValueError), checked before anything else: hours, weekday or minute invalid as in the opening-hours rules; distance_km, subtotal or is_member invalid as in the delivery rules (a distance over 10 km is a ValueError, as there). The delivery rules also need an hour: it is not an argument here, it is the hour of the service moment (step 5), but the arguments above are validated at the start whatever that hour will be.

Steps, in this exact order:
1. open_now: whether the kitchen is open at (weekday, minute) (the opening-hours rules).
2. NEW RULE A (closing soon): when open_now, look at the 14 following minutes (minute+1 ... minute+14, rolling over to the next weekday after 1439 and from Sunday (6) to Monday (0)). When all of them are open, the status is "now" and the service moment is (weekday, minute). When any of them is closed, the status is "deferred_closing" and the service moment is the first open moment at or after the FIRST closed one of them (the rules of next_open).
3. When not open_now the status is "deferred_closed" and the service moment is next_open of (weekday, minute).
4. When the service moment does not exist (next_open gives None) return {{"status": "unavailable", "service": None, "fee": None}}.
5. NEW RULE B (service hour): fee is the delivery fee for (distance_km, subtotal, the hour of the SERVICE moment, is_member), the hour being its minute // 60.
6. NEW RULE C (deferred discount): when the status is not "now" and subtotal >= 5000, fee = max(0, fee - 200), applied after the free-delivery rule (a fee that is already 0 stays 0).
Return {{"status": ..., "service": [weekday, minute], "fee": ...}}."""
    return "\n\n".join([steps, _block("Rules of the opening hours (verbatim):", OU.OPEN_RULES), _block("Rules of next_open (verbatim):", OU.SPEC["next_open"]),
                        _block("Rules of delivery (verbatim):", OU.FEE_RULES)])


def _spec_slot_plan():
    steps = f"""slot_plan(orders, slot_minutes, capacity, min_gap, dup_window) plans pickup slots for orders and reports when the counter is busy. orders is a list of [id, ready] (id a str, ready an int >= 0: minutes); slot_minutes and capacity are ints >= 1; min_gap and dup_window are ints >= 0.
{COMMON}

Argument errors (ValueError), checked before anything else: orders is not a list, an order is not a list [str, int >= 0] of exactly 2 items, or any of the four ints is not an int in its range.

Steps, in this exact order:
1. NEW RULE A (duplicates): apply the rules of dedupe_events to the list of [id, ready] with window dup_window. kept is the list of indexes it keeps (ascending); dropped is every other index (ascending).
2. NEW RULE B (express lane): a kept order whose id starts with "x-" (lower-case x, case-sensitive) is an express order. The express orders are scheduled together by schedule_slots with capacity 1 (their own lane); all the other kept orders are scheduled together by schedule_slots with the given capacity (the normal lane). Each lane keeps the relative order of kept.
3. slots lists [id, slot_start] for every kept order in kept order, the slot start being the one its lane gave it.
4. NEW RULE C (busy windows): busy is merge_slots (with min_gap) applied to the spans [start, min(1440, start + slot_minutes)] of the slots whose start is below 1440; a slot that starts at 1440 or later is listed in slots but ignored in busy.
Return {{"slots": ..., "busy": ..., "dropped": ...}}."""
    return "\n\n".join([steps, _block("Rules of dedupe_events (verbatim):", OU.SPEC["dedupe_events"]), _block("Rules of schedule_slots (verbatim):", OU.SPEC["schedule_slots"]),
                        _block("Rules of merge_slots (verbatim):", OU.SPEC["merge_slots"])])


def _spec_refund_quote():
    steps = f"""refund_quote(lines, prices, coupon, distance_km, hour, is_member, returned, delivered) computes what to refund when part (or all) of a priced order is returned. lines, prices and coupon follow the cart rules (vat_percent is 15); distance_km, hour and is_member the delivery rules; returned is a list of [name, qty] (str, int >= 1); delivered is a bool.
{COMMON}

Argument errors (ValueError), checked before anything else: delivered is not a bool; returned is not a list; the cart (lines, prices, coupon) is invalid by the cart rules (a bad coupon is an error HERE, not a returned problem); distance_km, hour or is_member invalid by the delivery rules (a distance over 10 km too); an entry of returned is not a list [str, int >= 1]; an entry returns more of a name than the lines hold (counting what the earlier entries of returned already took, and counting a name that appears on several lines once, summed).

Steps, in this exact order:
1. The ORIGINAL order is priced by the cart rules: orig_total and orig_vat. Its delivery fee fee0 is the delivery rules applied with subtotal = orig_total (and the given distance_km, hour, is_member).
2. The REMAINING lines are what is left after subtracting returned (a name with 0 left disappears). NEW RULE A: when something is left, it is priced AGAIN with the SAME coupon (the coupon is re-evaluated on the remaining cart: a BOGO of an item that is no longer there, for instance, gives no discount): rem_total and rem_vat; rem_fee is the delivery rules applied with subtotal = rem_total. When nothing is left, rem_total = rem_vat = rem_fee = 0.
3. goods_refund = orig_total - rem_total; vat_refund = orig_vat - rem_vat.
4. NEW RULE B (delivery): when delivered is True, delivery_refund = 0. Otherwise delivery_refund = fee0 - rem_fee. It is NEGATIVE when the remaining cart no longer reaches a free-delivery threshold: the customer then owes the difference.
5. NEW RULE C (points): points_clawback = P(orig_total) - P(rem_total), where P(x) is the first element of loyalty_points for ONE order of amount x counted on its own day (orders [[0, x]], today 0).
refund_total = goods_refund + delivery_refund.
Return {{"goods_refund": ..., "vat_refund": ..., "delivery_refund": ..., "refund_total": ..., "points_clawback": ...}}."""
    return "\n\n".join([steps, _block("Rules of the cart (verbatim):", OU.PRICE_RULES), _block("Rules of delivery (verbatim):", OU.FEE_RULES),
                        _block("Rules of loyalty_points (verbatim):", OU.SPEC["loyalty_points"])])


def _spec_hours_report():
    steps = f"""hours_report(hours, weekday, minute) normalizes opening hours and reports on the week. hours, weekday and minute follow the opening-hours rules (anything invalid is a ValueError, exactly as in is_open).
{COMMON}

Steps, in this exact order:
1. NEW RULE A (normalization): every span [open, close] of a weekday d becomes plain intervals inside single days. When close > open: the interval [open, close] of day d. Otherwise (close <= open: the span crosses midnight): the interval [open, 1440] of day d and, when close > 0, the interval [0, close] of day (d + 1) mod 7. For each of the 7 days merge all its intervals (its own and those spilled over from the previous day) with merge_slots and min_gap 0, so overlapping or touching intervals become one. normalized is a dict from the day as a str ("0" .. "6") to its merged list of [start, end] sorted by start, only for the days that have at least one interval.
2. weekly_minutes = the total length of all the normalized intervals.
3. NEW RULE B (longest closed stretch): the week is a cycle of 7 * 1440 minutes (Sunday's last minute is followed by Monday's first). Intervals that touch across midnight (the end 1440 of a day and the start 0 of the next day, Sunday to Monday included) belong to one open run. longest_closed is the length of the longest stretch of consecutive closed minutes in the cycle: 10080 when nothing is open and 0 when everything is.
4. open_now and next_open are those of the opening-hours rules at (weekday, minute) (next_open is None when the kitchen never opens).
Return {{"normalized": ..., "weekly_minutes": ..., "open_now": ..., "next_open": ..., "longest_closed": ...}}."""
    return "\n\n".join([steps, _block("Rules of the opening hours (verbatim):", OU.OPEN_RULES), _block("Rules of next_open (verbatim):", OU.SPEC["next_open"]),
                        _block("Rules of merge_slots (verbatim):", OU.SPEC["merge_slots"])])


SPEC = {"quote_v3": _spec_quote_v3(), "intake_batch": _spec_intake_batch(), "accept_order": _spec_accept_order(), "slot_plan": _spec_slot_plan(),
        "refund_quote": _spec_refund_quote(), "hours_report": _spec_hours_report()}

# the modified sub-function (its own unit in the decomposition)
SPEC_SUB = {}


def _sub_delivery_fee_m_spec():
    head = ("delivery_fee_m(distance_km, subtotal, hour, is_member) is the delivery fee of a delivery with ONE change: the free-delivery thresholds of a MEMBER are 8000 "
            "(12000 during surge hours); a non-member keeps 10000 (15000 during surge hours). The base fee, the surge rule and the member cap are unchanged. Argument "
            "errors raise ValueError; a bool is never accepted where an int is expected.")
    return head + "\n\n" + _block("Rules of delivery (verbatim; the free-delivery thresholds of a MEMBER are replaced as said above):", OU.FEE_RULES)


SPEC_SUB["delivery_fee_m"] = _sub_delivery_fee_m_spec()
SUB_PARAMS = {"delivery_fee_m": ["distance_km", "subtotal", "hour", "is_member"]}
SUB_DIFFICULTY = {"delivery_fee_m": 0.5}

# ------------------------------------------------------------------------------------------------------------------------- golden
HOURS_NIGHT = {"4": [[1080, 120]], "5": [[600, 700]]}
HOURS_DAY = {"0": [[600, 1380]], "1": [[600, 1380]], "2": [[600, 1380]], "3": [[600, 1380]], "4": [[780, 1440]], "5": [[780, 180]], "6": [[780, 1380]]}
GOLDEN = {
    "quote_v3": [
        ["2 burger\ncola x1", MENU, None, 3.2, 15, False, [], 100, False],                                   # nothing new used: the plain quote with cash rounding
        ["2 burger", MENU, "PCT١٠", 1, 10, False, [], 100, False],                                           # A: Arabic-Indic digits in the coupon
        ["4 burger", MENU, None, 1, 10, False, [[100, 25000], [99, 15000]], 100, True],                       # B: redemption
        ["3 burger\n2 fries", MENU, None, 4, 10, True, [], 100, False],                                       # C: a member is free from 8000
        ["3 burger\n2 fries", MENU, None, 4, 10, False, [], 100, False],                                      # C: the same order, not a member
        ["3 burger\nfries", MENU, None, 4, 10, True, [[100, 30000]], 100, True],                              # B and C: the redemption takes the total below 8000
        ["2 7up", MENU, "OFF25", 1, 10, False, [], 100, False],                                               # D: an exact half rounds up
        ["3 7up", MENU, "PCT10", 1, 10, False, [], 100, False],                                               # D: rounds down (negative rounding)
        ["2 burger\n", MENU, None, 11, 10, False, [], 100, False],
    ],
    "intake_batch": [
        [[["ORD-1", 10, "2 burger"], ["ord-1 ", 12, "2 burger"], ["ORD-2", 14, "cola"]], 5, MENU],              # A: the same key
        [[["ORD-١", 10, "2 burger"], ["ord-1", 11, "cola"]], 5, MENU],                                         # A: Arabic-Indic digit in the id
        [[["a", 0, "2 burger\ncoupon: pct10"]], 0, MENU],                                                      # B: a coupon line
        [[["a", 0, "2 burger\nCoupon:PCT10\ncoupon: OFF100"]], 0, MENU],                                       # B: a second coupon line
        [[["a", 0, "coupon: ٠٠"], ["b", 1, "cola\ncoupon:"]], 0, MENU],                                        # B: only a coupon / an empty coupon
        [[["a", 0, "2 burger\n  \nzzz\nfries"], ["b", 1, "burger x\n3 falafel"]], 0, MENU],
        [[["a", 0, "cola"], ["a", 9, "cola"], ["a", 18, "cola"]], 10, MENU],
    ],
    "accept_order": [
        [HOURS_NIGHT, 4, 1085, 3, 6000, False],                                                               # open and staying open: now
        [HOURS_NIGHT, 4, 1425, 3, 6000, False],                                                               # A: closing soon is NOT checked here: open until 120 next day
        [HOURS_NIGHT, 5, 110, 3, 6000, False],                                                                # A: 10 minutes before closing: deferred_closing
        [HOURS_NIGHT, 5, 130, 3, 6000, False],                                                                # closed: deferred_closed
        [{"5": [[720, 800]]}, 5, 710, 3, 3000, False],                                                         # B: ordered at 11:50, served at 12:00 (surge): the service hour decides
        [HOURS_DAY, 2, 1370, 2, 7000, False],                                                                 # A: rolls over to the next weekday
        [HOURS_NIGHT, 0, 0, 3, 9000, False],                                                                  # C: a deferred order with a big subtotal
        [{}, 2, 100, 3, 1000, False],                                                                         # never open: unavailable
    ],
    "slot_plan": [
        [[["a", 0], ["a", 2], ["b", 3], ["c", 3]], 5, 1, 0, 3],                                                # A: a duplicate inside the window
        [[["a", 0], ["x-1", 3], ["b", 3], ["c", 3]], 5, 1, 0, 0],                                              # B: the express lane has its own capacity
        [[["x-1", 3], ["x-2", 3], ["x-3", 3]], 5, 3, 0, 0],                                                    # B: express capacity is 1 whatever capacity says
        [[["a", 0], ["b", 12]], 5, 2, 3, 0],                                                                   # C: merged windows with a gap of 3
        [[["a", 1435], ["b", 1436], ["c", 1437]], 10, 1, 0, 0],                                                # C: slots past the end of the day are not busy
        [[], 5, 1, 0, 0],
    ],
    "refund_quote": [
        [[["burger", 3], ["cola", 2]], PRICES, "PCT10", 3, 15, False, [["burger", 2]], False],                 # A: the coupon is re-evaluated
        [[["burger", 3], ["cola", 2]], PRICES, "BOGO:burger", 3, 15, False, [["burger", 3]], False],           # A: a BOGO that no longer applies
        [[["burger", 4]], PRICES, None, 3, 10, False, [["burger", 1]], False],                                 # B: the free delivery is lost (a negative refund)
        [[["burger", 4]], PRICES, None, 3, 10, True, [["burger", 1]], True],                                   # B: delivered: no delivery refund
        [[["burger", 4]], PRICES, None, 3, 10, False, [["burger", 4]], False],                                 # B: everything returned before delivery
        [[["burger", 9]], PRICES, None, 3, 10, False, [["burger", 2]], True],                                  # C: the 20000 bonus is lost
        [[["burger", 1]], PRICES, None, 3, 10, False, [["burger", 2]], False],                                 # ValueError: more than ordered
    ],
    "hours_report": [
        [HOURS_NIGHT, 4, 1100],                                                                               # A: spills into the next day, merges with the next day's own span
        [{"0": [[600, 600]]}, 0, 599],                                                                        # A: a full 24 hours
        [{"0": [[600, 700], [650, 800], [800, 900]]}, 0, 0],                                                  # A: overlapping and touching spans
        [{"6": [[1200, 300]], "0": [[300, 400]]}, 6, 1300],                                                   # A and B: Sunday spills into Monday, which touches its own span
        [{}, 3, 100],                                                                                         # B: never open
        [{str(d): [[0, 1440]] for d in range(7)}, 3, 100],                                                    # B: always open
        [HOURS_DAY, 1, 599],
    ],
}

# ------------------------------------------------------------------------------------------------- edge cases (hidden suites, never shown)
EDGE = {
    "quote_v3": [
        ["3 burger\nfries", MENU, None, 4, 10, True, [[100, 30000]], 100, False],
        ["3 burger\nfries", MENU, None, 4, 10, True, [[100, 30000]], 100, True],
        ["4 burger", MENU, None, 4, 20, True, [], 100, False],
        ["5 burger", MENU, None, 4, 20, True, [], 100, False],
        ["4 burger\nfries", MENU, None, 4, 20, True, [], 100, False],
        ["4 burger", MENU, "PCT25", 2, 12, False, [[100, 25000]], 100, True],
        ["", MENU, None, 1, 1, False, [], 100, False],
        ["burger", MENU, "PCT١٠٠", 1, 1, False, [], 100, False],
        ["burger", MENU, None, 1, 1, False, [], 100, 1],
        ["burger", MENU, None, 1, 1, False, [[100, 5]], "100", False],
        ["burger", MENU, None, 10.5, 1, False, [], 100, False],
        ["2 7up", MENU, "OFF75", 1, 10, False, [], 100, False],
        ["burger", MENU, 5, 1, 10, False, [], 100, False],
        ["burger", [], None, 1, 10, False, [], 100, False],
    ],
    "intake_batch": [
        [[["ORD-1", 0, "cola"], ["ord-1", 6, "cola"], ["ORD-1", 12, "cola"]], 6, MENU],
        [[["ORD-1", 0, "cola"], ["ORD-1", 5, "cola"]], 5, MENU],
        [[["١", 0, "cola"], ["1", 3, "cola"], [" 1 ", 9, "cola"]], 5, MENU],
        [[["a", 0, ""], ["b", 0, "  \n  "], ["c", 0, "coupon: PCT10"]], 0, MENU],
        [[["a", 0, "COUPON: pct10\n2 burger"], ["b", 1, "2 burger\r\ncoupon: PCT١٠"]], 0, MENU],
        [[["a", 0, "2 burger\ncoupon: FREE"]], 0, MENU],
        [[["a", 0, "coupon: PCT10 \ncoupon: PCT10"]], 0, MENU],
        [[["a", 0, "zzz\n???"]], 0, MENU],
        [[["a", 0, "zzz\n0 burger"], ["b", 1, "burger\nzzz\n2 cola"]], 0, MENU],
        [[["a", True, "cola"]], 0, MENU],
        [[["a", 0, "cola"]], -1, MENU],
        [[["a", 0]], 0, MENU],
        [[], 0, MENU],
    ],
    "accept_order": [
        [HOURS_NIGHT, 5, 105, 3, 5000, False],
        [HOURS_NIGHT, 5, 106, 3, 5000, False],
        [HOURS_NIGHT, 5, 107, 3, 4999, True],
        [HOURS_NIGHT, 5, 119, 3, 5000, False],
        [HOURS_NIGHT, 5, 120, 3, 5000, False],
        [HOURS_NIGHT, 4, 1079, 3, 5000, False],
        [HOURS_NIGHT, 4, 1080, 3, 5000, False],
        [HOURS_DAY, 6, 1370, 4, 7999, True],
        [HOURS_DAY, 6, 1380, 4, 8000, True],
        [{"6": [[0, 1440]], "0": [[0, 1440]]}, 6, 1430, 4, 5000, False],
        [{"2": [[1200, 1440]], "3": [[0, 60]]}, 2, 1426, 2, 12000, False],
        [HOURS_NIGHT, 7, 0, 3, 5000, False],
        [HOURS_NIGHT, 5, 130, 11, 5000, False],
        [HOURS_NIGHT, 5, 130, 3, True, False],
    ],
    "slot_plan": [
        [[["a", 0], ["a", 3], ["a", 6]], 5, 1, 0, 3],
        [[["a", 0], ["a", 3], ["a", 6]], 5, 1, 0, 2],
        [[["x-1", 0], ["x-1", 0], ["X-2", 0], ["x-2", 1]], 10, 2, 0, 0],
        [[["x-1", 0], ["a", 0], ["b", 0], ["c", 0], ["d", 0]], 10, 2, 0, 0],
        [[["a", 1430], ["b", 1430], ["c", 1430]], 10, 1, 0, 0],
        [[["a", 1439], ["b", 1439]], 1, 1, 0, 0],
        [[["a", 0], ["b", 10], ["c", 20]], 10, 1, 0, 0],
        [[["a", 0], ["b", 10], ["c", 25]], 10, 1, 5, 0],
        [[["a", 0], ["b", 10], ["c", 25]], 10, 1, 4, 0],
        [[["a", 0]], 0, 1, 0, 0],
        [[["a", 1435]], 7, 1, 0, 0],
        [[["a", 1435], ["b", 1436]], 7, 1, 0, 0],
        [[["a", -1]], 5, 1, 0, 0],
        [[["a", 0]], 5, 1, 0, True],
    ],
    "refund_quote": [
        [[["burger", 4]], PRICES, None, 3, 10, False, [["burger", 1]], False],
        [[["burger", 4], ["cola", 1]], PRICES, None, 3, 10, False, [["cola", 1]], False],
        [[["burger", 4], ["cola", 1]], PRICES, None, 3, 10, False, [["burger", 1]], False],
        [[["burger", 5], ["cola", 1]], PRICES, "OFF500", 3, 20, True, [["cola", 1]], False],
        [[["burger", 8]], PRICES, None, 3, 10, False, [["burger", 1]], False],
        [[["burger", 8]], PRICES, "PCT10", 3, 10, False, [["burger", 1]], False],
        [[["burger", 3], ["burger", 2]], PRICES, None, 3, 10, False, [["burger", 5]], False],
        [[["burger", 3]], PRICES, None, 3, 10, False, [["burger", 2], ["burger", 2]], False],
        [[["burger", 3]], PRICES, None, 3, 10, False, [["wrap", 1]], False],
        [[["burger", 3]], PRICES, None, 3, 10, False, [["burger", 0]], False],
        [[["burger", 3]], PRICES, "BAD", 3, 10, False, [["burger", 1]], False],
        [[["burger", 3]], PRICES, None, 12, 10, False, [["burger", 1]], False],
        [[["burger", 3]], PRICES, None, 3, 10, False, [], 1],
    ],
    "hours_report": [
        [{}, 2, 10],
        [{"3": []}, 3, 5],
        [{"0": [[0, 0]]}, 0, 0],
        [{"0": [[1080, 1080]], "1": [[0, 1080]]}, 0, 1200],
        [{"6": [[1380, 60]], "0": [[60, 120]]}, 0, 61],
        [{"6": [[1380, 61]], "0": [[60, 120]]}, 6, 1300],
        [{"3": [[100, 200], [200, 300], [50, 150]]}, 3, 250],
        [{"0": [[600, 1440]], "1": [[0, 100]]}, 0, 0],
        [{"0": [[600, 1440]], "1": [[1, 100]]}, 0, 0],
        [{"5": [[1000, 100]]}, 6, 99],
        [{"5": [[1000, 100]]}, 6, 100],
        [{"0": [[600, 700]], "3": [[600, 700]]}, 1, 800],
        [{"7": [[0, 10]]}, 0, 0],
        [{"0": [[0, 10]]}, 0, 1440],
    ],
}

# Cases the text does not determine are NOT used (v1.1 policy). None so far: every int-typed value rejects a bool by the common sentence of each spec, and the rules of
# the sub-functions are verbatim. The bias test (compare_external.py) may add some in comp_exclusions.json: {function: [args, ...]}.
EXCLUDED_V1_1 = {fn: [] for fn in ORDER}


# ------------------------------------------------------------------------------------------------------------------------- generators
def _rand_text(r, with_coupon=False):
    lines = []
    for _ in range(r.randint(1, 5)):
        lines.append(r.choice([r.choice(["2", "1", "3", "٤", "10", "5", "4"]) + r.choice([" ", "x ", " x ", "× "]) + r.choice(list(MENU) + (["zzz"] if r.random() < 0.08 else [])),
                               r.choice(list(MENU)) + r.choice([" 2", " x3", ""]), "", "  ", r.choice(["0 burger", "x", "5"]) if r.random() < 0.05 else "2 cola"]))
        if with_coupon and r.random() < 0.25:
            lines.append(r.choice(["coupon: PCT10", "Coupon:pct٢٥", "COUPON: OFF500", "coupon:", "coupon: BOGO:burger", "coupon: FREE", "coupon: OFF25"]))
    return r.choice(["\n", "\r\n", "\n\n"]).join(lines)


def _g_quote_v3(r):
    coupon = r.choice([None, None, "PCT10", "PCT١٠", "pct25", "OFF1000", "OFF25", "OFF75", "BOGO:burger", "bad", "PCT100", " PCT10 "])
    pts = OU._g_loyalty_points(r)
    # quantities that put the total close to the delivery thresholds (8000, 10000, 12000, 15000) much more often than uniform choice would
    base = r.choice([r.choice(["3 burger\nfries", "4 burger", "5 burger", "4 burger\nfries", "3 burger\n2 fries", "6 burger", "2 falafel\n3 burger", "6 burger\n2 cola"]),
                     _rand_text(r)])
    return [base, MENU, coupon, r.choice([0, 1.5, 2, 4, 5.5, 9.99, 10, 10.5, 20]), r.choice([10, 11, 12, 13, 14, 19, 20, 21, 22, 3, 15]), r.random() < 0.55,
            pts[0], pts[1], r.random() < 0.6]


def _g_intake_batch(r):
    ids = ["ORD-1", "ord-1", "ORD-١", " ord-1", "ORD-2", "Ord-٢ ", "x", "X"]
    events = [[r.choice(ids), r.randint(0, 30), _rand_text(r, with_coupon=True)] for _ in range(r.randint(0, 6))]
    return [events, r.choice([0, 1, 3, 5, 10, 20]), MENU]


def _g_accept_order(r):
    hours = OU._rand_hours(r) if r.random() < 0.6 else r.choice([HOURS_NIGHT, HOURS_DAY, {"2": [[1200, 1440]], "3": [[0, 60]]}])
    spans = [s for sp in hours.values() for s in sp] or [[0, 0]]
    o, c = r.choice(spans)
    minute = (r.choice([o, c % 1440, c]) + r.choice([0, 0, -1, -14, -15, -16, 1, 5, -100])) % 1440 if r.random() < 0.85 else r.randint(0, 1439)
    weekday = r.randint(0, 6)
    subtotal = r.choice([0, 4999, 5000, 5001, 7999, 8000, 9999, 10000, 11999, 12000, 14999, 15000, r.randint(0, 20000)])
    return [hours, weekday, minute, r.choice([0, 1.5, 2, 3.5, 5, 7, 10, 10.01]), subtotal, r.random() < 0.5]


def _g_slot_plan(r):
    ids = ["a", "b", "c", "x-1", "x-2", "X-3", "d", "x-"]
    start = r.choice([0, 0, 1400, 1430])
    orders = [[r.choice(ids) + (str(i) if r.random() < 0.5 else ""), start + r.choice([0, 1, 3, 4, 5, 6, 9, 10, 11, r.randint(0, 40)])] for i in range(r.randint(0, 8))]
    return [orders, r.choice([1, 5, 7, 10, 15, 60]), r.choice([1, 1, 2, 3]), r.choice([0, 0, 1, 5, 10]), r.choice([0, 0, 3, 5, 10])]


def _g_refund_quote(r):
    names = list(PRICES)
    lines = [[r.choice(names), r.choice([1, 2, 3, 4, 5, 8, 9])] for _ in range(r.randint(1, 3))]
    left = {}
    for n, q in lines:
        left[n] = left.get(n, 0) + q
    returned = []
    for _ in range(r.randint(0, 3)):
        open_names = [n for n, q in left.items() if q > 0]
        if r.random() < 0.04 or not open_names:
            returned.append([r.choice(names + ["wrap"]), r.randint(1, 3)])  # now and then something that cannot be returned
            continue
        n = r.choice(open_names)
        q = r.randint(1, left[n])
        left[n] -= q
        returned.append([n, q])
    coupon = r.choice([None, None, None, "PCT10", "pct25", "OFF500", "OFF2000", "BOGO:" + r.choice(names), "BOGO:" + r.choice(names), "FREE" if r.random() < 0.3 else None])
    return [lines, PRICES, coupon, r.choice([0, 1.5, 3, 4.99, 5.5, 9, 10, 3, 4, 2]), r.choice([10, 12, 15, 20, 3]), r.random() < 0.4, returned, r.random() < 0.4]


def _g_hours_report(r):
    return [OU._rand_hours(r), r.randint(0, 6), r.choice([0, 59, 60, 119, 120, 599, 600, 1079, 1080, 1379, 1380, 1439, r.randint(0, 1439)])]


GEN = {fn: globals()["_g_" + fn] for fn in ORDER}
GEN_SUB = {"delivery_fee_m": OU._g_delivery_fee}
GOLDEN_SUB = {"delivery_fee_m": [[3, 9000, 10, True], [3, 9000, 10, False], [3, 11999, 20, True], [3, 12000, 20, True], [3, 10000, 10, False], [4, 3000, 20, True]]}
EDGE_SUB = {"delivery_fee_m": [[3, 7999, 10, True], [3, 8000, 10, True], [3, 8000, 20, True], [3, 11999, 20, True], [3, 12000, 20, True], [3, 9999, 10, False], [3, 10000, 10, False],
                              [3, 14999, 20, False], [3, 15000, 20, False], [12, 100, 10, True], [3, 100, 24, True], [3, True, 10, True]]}


# ---------------------------------------------------------------------------------------------------------------------------- mutants
def _patch(name, old, new, scope=None):
    return {"name": name, "old": old, "new": new, "scope": scope}


# rule_* mutants switch ONE new rule off: the golden examples ALONE must catch each of them ("at least one golden example per new rule").
# the other mutants are realistic mistakes; some of them hide behind a threshold on a DERIVED value and are what the directed search (P6) is for.
MUTANTS = {
    "quote_v3": [
        _patch("rule_A_off", "code = normalize_digits(coupon) if isinstance(coupon, str) else coupon", "code = coupon", "quote_v3"),
        _patch("rule_B_off", "redeemed = min(points, priced[\"total\"] * 20 // 100) if redeem else 0", "redeemed = 0", "quote_v3"),
        _patch("rule_C_off", "fee = delivery_fee_m(distance_km, total, hour, is_member)", "fee = delivery_fee(distance_km, total, hour, is_member)", "quote_v3"),
        _patch("rule_D_off", "due = (exact + 25) // 50 * 50", "due = exact", "quote_v3"),
        _patch("fee_on_cart_total", "fee = delivery_fee_m(distance_km, total, hour, is_member)", "fee = delivery_fee_m(distance_km, priced[\"total\"], hour, is_member)", "quote_v3"),
        _patch("vat_on_cart_total", "\"vat\": _vat_of(total)", "\"vat\": _vat_of(priced[\"total\"])", "quote_v3"),
        _patch("redeem_cap_on_subtotal", "priced[\"total\"] * 20 // 100", "priced[\"subtotal\"] * 20 // 100", "quote_v3"),
        _patch("rounding_down", "due = (exact + 25) // 50 * 50", "due = exact // 50 * 50", "quote_v3"),
        _patch("rounding_half_down", "due = (exact + 25) // 50 * 50", "due = (exact + 24) // 50 * 50", "quote_v3"),
        _patch("member_threshold_one_late", "((12000 if surge else 8000) if is_member else (15000 if surge else 10000))", "((12000 if surge else 8000) if is_member else (15000 if surge else 10000)) + 1", "delivery_fee_m"),
        _patch("member_surge_threshold_8000", "(12000 if surge else 8000) if is_member", "(8000) if is_member", "delivery_fee_m"),
        _patch("points_checked_only_when_redeeming", "points = loyalty_points(orders, today)[0]\n    parsed", "points = loyalty_points(orders, today)[0] if redeem else 0\n    parsed", "quote_v3"),
    ],
    "intake_batch": [
        _patch("rule_A_off", "kept = dedupe_events([[normalize_digits(ev[0]).strip().lower(), ev[1]] for ev in events], window)", "kept = dedupe_events([[ev[0], ev[1]] for ev in events], window)", "intake_batch"),
        _patch("rule_B_off", "if s[:7].lower() == \"coupon:\":", "if False:", "intake_batch"),
        _patch("ids_not_stripped", "[[normalize_digits(ev[0]).strip().lower(), ev[1]]", "[[normalize_digits(ev[0]).lower(), ev[1]]", "intake_batch"),
        _patch("ids_case_sensitive", "[[normalize_digits(ev[0]).strip().lower(), ev[1]]", "[[normalize_digits(ev[0]).strip(), ev[1]]", "intake_batch"),
        _patch("coupon_prefix_case_sensitive", "if s[:7].lower() == \"coupon:\":", "if s[:7] == \"coupon:\":", "intake_batch"),
        _patch("second_coupon_replaces_first", "if coupon is not None:", "if False:", "intake_batch"),
        _patch("empty_coupon_ignored", "coupon = s[7:].strip()", "coupon = s[7:].strip() or None", "intake_batch"),
        _patch("reading_goes_on_after_unknown_item", "problem = {\"status\": \"unknown_item\", \"item\": name}\n                break", "problem = problem or {\"status\": \"unknown_item\", \"item\": name}\n                continue", "intake_batch"),
        _patch("grand_total_adds_vat", "grand += priced[\"total\"]", "grand += priced[\"total\"] + priced[\"vat\"]", "intake_batch"),
        _patch("dropped_always_empty", "dropped = [i for i in range(len(events)) if i not in kept_set]", "dropped = []", "intake_batch"),
        _patch("result_id_normalized", "res = {\"index\": i, \"id\": events[i][0]}", "res = {\"index\": i, \"id\": normalize_digits(events[i][0]).strip()}", "intake_batch"),
    ],
    "accept_order": [
        _patch("rule_A_off", "for k in range(1, 15):", "for k in range(1, 1):", "accept_order"),
        _patch("rule_B_off", "fee = delivery_fee(distance_km, subtotal, service[1] // 60, is_member)", "fee = delivery_fee(distance_km, subtotal, minute // 60, is_member)", "accept_order"),
        _patch("rule_C_off", "if status != \"now\" and subtotal >= 5000:", "if False:", "accept_order"),
        _patch("lookahead_13_minutes", "for k in range(1, 15):", "for k in range(1, 14):", "accept_order"),
        _patch("lookahead_15_minutes", "for k in range(1, 15):", "for k in range(1, 16):", "accept_order"),
        _patch("service_from_the_order_minute", "status, service = \"deferred_closing\", next_open(hours, first_closed[0], first_closed[1])", "status, service = \"deferred_closing\", next_open(hours, weekday, minute)", "accept_order"),
        _patch("discount_needs_more_than_5000", "if status != \"now\" and subtotal >= 5000:", "if status != \"now\" and subtotal > 5000:", "accept_order"),
        _patch("discount_can_go_negative", "fee = max(0, fee - 200)", "fee = fee - 200", "accept_order"),
        _patch("no_weekday_rollover", "return (weekday + t // 1440) % 7, t % 1440", "return weekday, t % 1440", "_moment"),
        _patch("no_sunday_to_monday_wrap", "return (weekday + t // 1440) % 7, t % 1440", "return weekday + t // 1440, t % 1440", "_moment"),
    ],
    "slot_plan": [
        _patch("rule_A_off", "kept = dedupe_events(orders, dup_window)", "kept = list(range(len(orders)))", "slot_plan"),
        _patch("rule_B_off", "express = [i for i in kept if orders[i][0].startswith(\"x-\")]", "express = []", "slot_plan"),
        _patch("rule_C_off", "busy = merge_slots([[s, min(1440, s + slot_minutes)] for _, s in slots if s < 1440], min_gap)", "busy = [[s, s + slot_minutes] for _, s in slots]", "slot_plan"),
        _patch("express_lane_has_full_capacity", "for lane, cap in ((express, 1), (normal, capacity)):", "for lane, cap in ((express, capacity), (normal, capacity)):", "slot_plan"),
        _patch("express_prefix_case_insensitive", "express = [i for i in kept if orders[i][0].startswith(\"x-\")]\n    normal = [i for i in kept if not orders[i][0].startswith(\"x-\")]", "express = [i for i in kept if orders[i][0].lower().startswith(\"x-\")]\n    normal = [i for i in kept if not orders[i][0].lower().startswith(\"x-\")]", "slot_plan"),
        _patch("busy_not_clipped_to_the_day", "min(1440, s + slot_minutes)", "s + slot_minutes", "slot_plan"),
        _patch("busy_includes_a_slot_at_1440", "if s < 1440], min_gap)", "if s <= 1440], min_gap)", "slot_plan"),
        _patch("min_gap_ignored", "slot_minutes)] for _, s in slots if s < 1440], min_gap)", "slot_minutes)] for _, s in slots if s < 1440], 0)", "slot_plan"),
        _patch("duplicate_window_one_short", "kept = dedupe_events(orders, dup_window)", "kept = dedupe_events(orders, max(0, dup_window - 1))", "slot_plan"),
    ],
    "refund_quote": [
        _patch("rule_A_off", "rem = price_cart(left, prices, coupon, VAT)", "rem = price_cart(left, prices, None, VAT)", "refund_quote"),
        _patch("rule_B_off", "delivery = 0 if delivered else fee0 - rem_fee", "delivery = 0 if delivered else (fee0 if not left else 0)", "refund_quote"),
        _patch("rule_C_off", "\"points_clawback\": loyalty_points([[0, orig[\"total\"]]], 0)[0] - loyalty_points([[0, rem_total]], 0)[0]", "\"points_clawback\": 0", "refund_quote"),
        _patch("delivery_refund_never_negative", "delivery = 0 if delivered else fee0 - rem_fee", "delivery = 0 if delivered else max(0, fee0 - rem_fee)", "refund_quote"),
        _patch("remaining_fee_on_the_original_total", "delivery_fee(distance_km, rem[\"total\"], hour, is_member)", "delivery_fee(distance_km, orig[\"total\"], hour, is_member)", "refund_quote"),
        _patch("clawback_on_the_refunded_amount", "loyalty_points([[0, orig[\"total\"]]], 0)[0] - loyalty_points([[0, rem_total]], 0)[0]", "loyalty_points([[0, orig[\"total\"] - rem_total]], 0)[0]", "refund_quote"),
        _patch("vat_refund_on_the_refunded_amount", "orig[\"vat\"] - rem_vat", "(2 * goods * VAT + (100 + VAT)) // (2 * (100 + VAT))", "refund_quote"),
        _patch("return_limit_per_entry", "if have.get(r[0], 0) < r[1]:", "if sum(q for n, q in lines if n == r[0]) < r[1]:", "refund_quote"),
        _patch("full_return_keeps_the_fee", "rem_total = rem_vat = rem_fee = 0", "rem_total = rem_vat = 0\n        rem_fee = fee0", "refund_quote"),
    ],
    "hours_report": [
        _patch("rule_A_off", "                if c > 0:\n                    per_day[(d + 1) % 7].append([0, c])", "                pass", "hours_report"),
        _patch("rule_B_off", "gaps = [runs[i + 1][0] - runs[i][1] for i in range(len(runs) - 1)] + [runs[0][0] + 7 * 1440 - runs[-1][1]]", "gaps = [runs[i + 1][0] - runs[i][1] for i in range(len(runs) - 1)]", "hours_report"),
        _patch("touching_intervals_not_merged", "        merged = merge_slots(per_day[d], 0)", "        merged = []\n        for s, e in sorted(per_day[d]):\n            if merged and s < merged[-1][1]:\n                merged[-1][1] = max(merged[-1][1], e)\n            else:\n                merged.append([s, e])", "hours_report"),
        _patch("full_day_span_does_not_spill", "            if c > o:\n                per_day[d].append([o, c])\n            else:", "            if c > o:\n                per_day[d].append([o, c])\n            elif c == o:\n                per_day[d].append([o, 1440])\n            else:", "hours_report"),
        _patch("empty_days_listed", "        if merged:\n            normalized[str(d)] = merged", "        normalized[str(d)] = merged", "hours_report"),
        _patch("sunday_spills_onto_sunday", "per_day[(d + 1) % 7].append([0, c])", "per_day[min(d + 1, 6)].append([0, c])", "hours_report"),
        _patch("never_open_is_zero", "longest = 7 * 1440", "longest = 0", "hours_report"),
        _patch("next_open_dropped", "\"next_open\": next_open(hours, weekday, minute)", "\"next_open\": None", "hours_report"),
    ],
}


def apply_mutant(source, mutant):
    """The reference source with ONE patch applied inside the named function (or anywhere when scope is None). The patch must match exactly once in that scope."""
    import ast
    scope = mutant["scope"]
    if scope is None:
        assert source.count(mutant["old"]) == 1, mutant["name"]
        return source.replace(mutant["old"], mutant["new"])
    tree = ast.parse(source)
    node = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == scope)
    lines = source.splitlines(keepends=True)
    start, end = node.lineno - 1, node.end_lineno
    body = "".join(lines[start:end])
    assert body.count(mutant["old"]) == 1, f"{mutant['name']}: patch found {body.count(mutant['old'])}x in {scope}"
    return "".join(lines[:start]) + body.replace(mutant["old"], mutant["new"]) + "".join(lines[end:])


# ---------------------------------------------------------------------------------------------------------------------- hidden / extra
def _skip(fn):
    """The v1.1 exclusions and the golden examples (a hidden input is never one a model has been shown)."""
    return {repr(a) for a in EXCLUDED_V1_1.get(fn, [])} | {repr(a) for a in GOLDEN.get(fn, []) + GOLDEN_SUB.get(fn, [])}


def hidden_inputs(fn, n_random=140, seed=20261204, edge=None, gen=None, extra_excluded=()):
    """Edge cases first, then seeded random inputs (duplicates and excluded cases dropped). The directed-search inputs are added by build_comp.py."""
    edge = EDGE[fn] if edge is None else edge
    gen = GEN[fn] if gen is None else gen
    r = random.Random(f"{seed}:{fn}:hidden")
    skip = _skip(fn) | {repr(a) for a in extra_excluded}
    out, seen = [], set()
    for args in list(edge) + [gen(r) for _ in range(n_random * 3)]:
        k = repr(args)
        if k in skip or k in seen:
            continue
        seen.add(k)
        out.append(args)
        if len(out) >= len(edge) + n_random:
            break
    return out


def extra_inputs(fn, n=40, seed=777, gen=None, edge=None):
    """Inputs the pyramid's differential voting may see: random, and never one of the hidden suite's random inputs."""
    gen = GEN[fn] if gen is None else gen
    r = random.Random(f"{seed}:{fn}:extra")
    hidden = {repr(a) for a in hidden_inputs(fn, gen=gen, edge=edge)}
    out, seen = [], set()
    while len(out) < n:
        a = gen(r)
        if repr(a) not in hidden and repr(a) not in seen:
            seen.add(repr(a))
            out.append(a)
    return out


def expected_for(fn, args):
    f = getattr(R, fn)
    try:
        return {"ok": f(*args)}
    except ValueError:
        return {"exc": "ValueError"}
