"""BOLTANE-HARD: unit definitions (spec text, golden examples, hidden-test generators). Same format as BOLTANE-ORDERS, harder units:
larger rule engines whose details interact (ordering of steps, tie-breaks, boundaries, validation of parts that are not used).
One source of truth. Everything a model sees is in SPEC + GOLDEN; the hidden inputs are never shown."""
import random

import reference as R

ALLOWED_IMPORTS = ["re", "math", "itertools", "functools", "collections", "bisect", "string", "datetime", "heapq"]

SPEC = {
    "cron_next": (
        "cron_next(expr, after) returns the first minute strictly AFTER the minute `after` at which the cron expression `expr` fires, as a list "
        "[year, month, day, hour, minute], or None if it does not fire again up to and including 2099-12-31 23:59. `after` is a list of five ints "
        "(a bool is never an int) [year, month, day, hour, minute] naming a real Gregorian date and time: year 1970..2099, month 1..12, the day must "
        "exist in that month (leap years: divisible by 4, except centuries not divisible by 400), hour 0..23, minute 0..59. There is no time zone and "
        "no daylight saving: every day has 24 hours, and the answer is always a minute later than `after` (never equal to it). The function must "
        "answer in well under a second for every input, including expressions that never fire (for example February 30th).\n"
        "expr is a str that is split on whitespace (str.split()) into exactly FIVE fields: minute (range 0..59), hour (0..23), day-of-month (1..31), "
        "month (1..12) and day-of-week (0..7, where 0 and 7 both mean Sunday, 1 = Monday ... 6 = Saturday). A field is a comma-separated list of items; "
        "an empty item (as in '1,,2' or a trailing comma) is invalid. An item is one of: '*' (every value of the field's range); '*/s' (every s-th value "
        "of the range, starting at the range's first value: 1 for day-of-month and month, 0 for the others, so month '*/5' is 1, 6, 11 and day-of-month "
        "'*/10' is 1, 11, 21, 31); 'a' (the single value a); 'a-b' (every value from a to b, a <= b); 'a-b/s' (every s-th value from a to b, starting "
        "at a). Numbers are ASCII digits only (no sign, no spaces, no other characters); s is an int >= 1 without an upper limit (a step larger than "
        "the range selects only the first value); a and b must lie inside the field's range, and for day-of-week the value 7 is allowed as a value and "
        "as the end of a range ('5-7' is Friday, Saturday and Sunday; '0-7' is every day; '*/2' is 0, 2, 4, 6). Every other form ('a/s', '*-5', 'MON', "
        "'?', '@daily', '1-2-3', '1/2/3') is invalid. After parsing, day-of-week 7 is the same as 0.\n"
        "A day fires when its month is selected and: if BOTH the day-of-month field text and the day-of-week field text differ from the single "
        "character '*' (so '*/2' counts as restricted), the day matches when its day-of-month is selected OR its weekday is selected; otherwise (at "
        "least one of the two fields is exactly '*') it matches when its day-of-month is selected AND its weekday is selected. On a matching day every "
        "combination of a selected hour and a selected minute fires. ValueError for: expr not a str; a number of fields other than five; any invalid "
        "item or value; `after` not a list of five ints or not a real date and time within the limits."),
    "kitchen_plan": (
        "kitchen_plan(orders, stations) simulates a restaurant kitchen and returns, for every order in the input order, [order_id, finish, late]. "
        "stations is a non-empty dict mapping a station name (str) to [capacity, close]: capacity is an int >= 1 (the number of identical slots; a "
        "running item occupies exactly one slot of its station) and close is None or an int >= 0 (no item may START at that station at a time "
        "t >= close; an item that has started always finishes). orders is a non-empty list of [order_id, placed, due, items]: order_id is a str (all "
        "ids different), placed and due are ints >= 0 (minutes), items is a non-empty list of [station, duration] with station a key of stations and "
        "duration an int >= 1. The items of one order are made strictly one after another in the listed order: item k+1 may start only when item k has "
        "finished; item 0 may start at time `placed` or later. ValueError for any violation of the above (a bool never counts as an int; the "
        "[capacity, close] lists and the [station, duration] lists must have exactly two entries).\n"
        "Simulation (all times are integers). The clock starts at the smallest `placed`. At each instant t do, in this order: (1) every running item "
        "whose end time is <= t finishes: it frees its slot and the next item of its order becomes ready from that end time on (when it was the last "
        "item, the order's finish is that end time). (2) For each station (stations are independent of each other) repeat: the READY items of the "
        "station are the next unstarted item of every order that has no running item, is not dropped, has placed <= t, has been ready since a time "
        "<= t, and whose station is this one; if there are none, stop for this station; if the station's close is not None and t >= close, every "
        "order that is ready for this station is DROPPED (it never starts or finishes another item; its finish stays None) and you stop for this "
        "station; if the station has no free slot, stop; otherwise start the ready item with the smallest key, in the lowest-numbered free slot of the "
        "station: it ends at t + duration, then repeat. The key of a ready item is (0 if its order is a RUSH order else 1, due, position of the order "
        "in the input list), where an order is RUSH when due - placed <= 10 (this difference may be negative). (3) The next instant is the smallest "
        "of: the end times of the running items (all are > t), and the ready times of non-dropped orders that have no running item, still have an "
        "unstarted item and are not ready yet (> t); when there is no such time the simulation ends.\n"
        "Result, per order in input order: [order_id, finish, late] where finish is the end time of its last item (None when the order was dropped) and "
        "late is max(0, finish - due) (None when finish is None)."),
    "loyalty_ledger": (
        "loyalty_ledger(events, rules, at_day) returns the state of one customer's loyalty points on day `at_day`. rules is a dict with exactly the keys "
        "'expiry_days' (int >= 1), 'window_days' (int >= 1) and 'tiers': a non-empty list of [threshold, name, multiplier] with threshold an int >= 0, "
        "strictly increasing from one entry to the next and the first threshold exactly 0, name a non-empty str and multiplier an int >= 100 (a "
        "percentage). events is a list (possibly empty) of [day, kind, amount]: day an int >= 0 with the days never decreasing along the list, kind "
        "'earn' or 'redeem', amount an int >= 1; at_day is an int that is not smaller than the last event day. ValueError for any violation (a bool "
        "never counts as an int).\n"
        "Process the events in list order. TIER at day d: Q is the sum of the BASE amounts (the 'amount' fields, not the multiplied points) of the "
        "'earn' events already processed (earlier in the list) whose day lies in [d - window_days + 1, d]; the tier is the entry with the highest "
        "threshold that is <= Q. An 'earn' event at day d with base amount a creates a LOT [d, points] with points = a * multiplier // 100, where the "
        "multiplier is that of the tier at day d computed BEFORE this event is added (a lot with 0 points is not created). A lot earned on day e is "
        "valid on the days e .. e + expiry_days - 1 and expired from day e + expiry_days on. A 'redeem' event at day d with amount a first looks at the "
        "VALID lots (valid on day d, points left > 0): if their remaining points add up to less than a, the event is REJECTED (its index in the list is "
        "recorded and nothing changes); otherwise a points are taken from the valid lots oldest first (earlier earn day first; lots of the same day "
        "in the order they were created), each lot giving all it has before the next one is used.\n"
        "Result: a dict with 'balance' (the points left in lots valid on day at_day), 'expired' (the points left in lots expired on day at_day, "
        "however long ago they expired), 'tier' (the tier NAME at day at_day, computed as above from all earn events), 'rejected' (the list of "
        "rejected event indexes, increasing) and 'lots' (the list of [earn_day, points_left] of the lots valid on day at_day with points left > 0, "
        "oldest first)."),
    "inventory_alloc": (
        "inventory_alloc(stock, subs, orders) allocates scarce stock to orders and returns {'orders': [...], 'stock': {...}}. stock is a non-empty dict "
        "sku (str) -> int >= 0. subs is a dict sku -> list of substitute skus: the key and every substitute must be keys of stock, a substitute is "
        "never its own key, and a list has no duplicates (substitution is one level only: the substitutes of a substitute are never used). orders is a "
        "list (possibly empty) of [order_id, priority, lines, allow_partial]: order_id a str (all different), priority an int (any sign; higher = more "
        "urgent), lines a non-empty list of [sku, qty] (sku a key of stock, qty an int >= 1; the same sku may appear several times) and allow_partial a "
        "bool. ValueError for any violation (a bool is never an int).\n"
        "Orders are served one at a time in the order of decreasing priority; equal priorities keep the input order. To serve an order work on a copy "
        "of the current stock and go through its lines in order: for a line [sku, qty] take as much as possible from sku (up to qty), then, while "
        "units are still missing, from each substitute of sku in the listed order (one unit of a substitute replaces one unit of sku); every unit "
        "taken reduces the working stock at once, so later lines see it. The allocation of the order lists, per sku, the total taken, in the order in "
        "which each sku was first taken. An order is SHORT when at least one of its lines could not be completed. A SHORT order is 'rejected' (nothing "
        "is taken from the real stock, allocation []) when allow_partial is false or when nothing at all could be taken; otherwise it is 'partial'. An "
        "order that is not short is 'filled'. Filled and partial orders keep their allocation: the real stock becomes the working stock.\n"
        "Result: 'orders' is the list [order_id, status, allocation] in the INPUT order, where status is 'filled', 'partial' or 'rejected' and allocation "
        "is a list of [sku, quantity]; 'stock' is the final stock dict with the same keys in the same order as the input."),
    "a1_range": (
        "a1_range(ref, max_rows, max_cols) parses a spreadsheet range written in A1 notation and returns [sheet, first_row, first_col, last_row, "
        "last_col]: 1-based, inclusive, sheet a str or None. max_rows and max_cols are ints >= 1 (the size of the sheet; a bool never counts as an "
        "int). Syntax of ref: an optional sheet prefix followed by the range. The sheet prefix is either an UNQUOTED name made only of ASCII letters, "
        "digits and underscore that does not start with a digit, followed by '!'; or a QUOTED name: a single quote, the name (any characters; a single "
        "quote inside the name is written as two single quotes; the name must not be empty), a single quote and '!'. The range is one or two "
        "endpoints separated by ONE colon; no space is allowed anywhere outside a quoted name. An endpoint is a CELL (column letters then row digits, "
        "like 'B7'), a COLUMN (letters only, like 'B') or a ROW (digits only, like '7'). Column letters are 1 to 3 ASCII letters, upper or lower case "
        "('b' = 'B'), A = 1, ..., Z = 26, AA = 27, ..., ZZZ = 18278; row digits are an ASCII number without leading zeros (so 0, 00 and 07 are "
        "invalid). A '$' may stand directly before the column letters and/or directly before the row digits of an endpoint ('$B$7', '$B', '$7', 'B$7') "
        "and changes nothing. Allowed shapes: a single CELL ('B7' gives that one cell); CELL:CELL (any two corners; the result is normalised so that "
        "first <= last in both directions); COLUMN:COLUMN (whole columns: rows 1..max_rows, columns in increasing order); ROW:ROW (whole rows: columns "
        "1..max_cols, rows in increasing order); CELL:COLUMN ('B7:D' = from row 7 down to max_rows, columns B..D in either order). Every other shape is "
        "invalid (a lone COLUMN or ROW, COLUMN:CELL, ROW:CELL, CELL:ROW, COLUMN:ROW, ROW:COLUMN, three endpoints, an empty part). Every column and "
        "every row that is used must be within max_cols and max_rows. ValueError for anything invalid (also when ref is not a str)."),
    "quote_v2": (
        "quote_v2(lines, menu, coupons, member) prices a restaurant order. menu is a non-empty dict name (str) -> [price, vat_rate, category]: price an "
        "int >= 0 in minor units that already INCLUDES VAT, vat_rate one of the ints 0, 5, 15, 20 (percent) and category a non-empty str without ':'. lines "
        "is a non-empty list of [name, qty] (name a key of menu, qty an int 1..99); lines with the same name are merged by adding their quantities (the "
        "merged line keeps the position of the first one), and the merged quantities of all lines must add up to at most 999 units. coupons is a list of "
        "at most two str, member a bool. ValueError for any violation (a bool never counts as an int).\n"
        "Amounts: line_total = price * merged qty; subtotal = the sum of the line totals. Coupons (each is stripped of surrounding whitespace first): "
        "'PCT<n>' (n written as one or two ASCII digits, 1 <= n <= 50), 'OFF<m>' (m ASCII digits, m >= 1) and 'CAT:<category>:<n>' (n one to three "
        "ASCII digits, 1 <= n <= 100; the category is compared case-sensitively and must be the category of at least one menu entry, even one that is "
        "not in the order); the keywords PCT, OFF and CAT are case-insensitive. Any other coupon is invalid. Two coupons are allowed only when they are "
        "one percentage-type coupon ('PCT' or 'CAT') and one 'OFF'; two percentage-type coupons, or two 'OFF' coupons, are invalid. Discounts are "
        "computed in this order, each on what is left: (1) member discount = subtotal // 20 when member is true, else 0; let rest = subtotal - member "
        "discount. (2) percentage-type coupon: 'PCT<n>' gives rest * n // 100; 'CAT:<c>:<n>' gives min(S_c * n // 100, rest), where S_c is the sum of "
        "the line totals of the lines whose menu category is c. (3) 'OFF<m>' gives min(m, rest - percentage discount). discount = the three added up; "
        "total = subtotal - discount.\n"
        "VAT: the discount is shared out over the lines in proportion to their line totals, by the largest-remainder method: each line gets "
        "floor(discount * line_total / subtotal); the units still missing are given one each to the lines with the largest remainders "
        "(discount * line_total) % subtotal, ties going to the earlier line (nothing is shared when discount or subtotal is 0). A line's amount after "
        "discount a = line_total - its share. The VAT contained in a line is a * r / (100 + r) with r the line's vat_rate, rounded to the nearest "
        "integer, exact halves rounding UP. vat = the sum of the lines' VAT; net = total - vat.\n"
        "Result: a dict with the keys 'subtotal', 'discount', 'member_discount', 'coupon_discount' (the discounts of steps 2 and 3 together), 'total', "
        "'vat', 'net' and 'lines' (a list, in merged order, of [name, qty, line_total, amount_after_discount, vat])."),
}

PARAMS = {"cron_next": ["expr", "after"], "kitchen_plan": ["orders", "stations"], "loyalty_ledger": ["events", "rules", "at_day"],
          "inventory_alloc": ["stock", "subs", "orders"], "a1_range": ["ref", "max_rows", "max_cols"], "quote_v2": ["lines", "menu", "coupons", "member"]}
DIFFICULTY = {"cron_next": 0.7, "kitchen_plan": 0.85, "loyalty_ledger": 0.8, "inventory_alloc": 0.7, "a1_range": 0.6, "quote_v2": 0.9}
ORDER = list(PARAMS)

MENU = {"burger": [2500, 15, "food"], "cola": [500, 5, "drink"], "water": [300, 0, "drink"], "wrap": [1800, 15, "food"], "kunafa": [1200, 5, "dessert"]}
RULES = {"expiry_days": 30, "window_days": 30, "tiers": [[0, "base", 100], [500, "silver", 110], [2000, "gold", 125]]}
STATIONS = {"grill": [1, None], "fry": [2, None], "bar": [1, 60]}

GOLDEN = {
    "cron_next": [["*/15 9-17 * * 1-5", [2026, 11, 6, 17, 50]], ["0 0 13 * 5", [2026, 11, 6, 0, 0]], ["0 0 1 * 1", [2026, 11, 1, 0, 0]],
                  ["30 4 29 2 *", [2096, 2, 29, 4, 30]], ["0 0 */10 */5 7", [2026, 1, 1, 0, 0]], ["0 0 30 2 *", [2026, 1, 1, 0, 0]],
                  ["61 * * * *", [2026, 1, 1, 0, 0]]],
    "kitchen_plan": [[[["a", 0, 20, [["grill", 10], ["fry", 5]]], ["b", 0, 12, [["grill", 10]]]], {"grill": [1, None], "fry": [1, None]}],
                     [[["x", 0, 5, [["grill", 4]]], ["y", 0, 30, [["grill", 4]]], ["z", 0, 8, [["grill", 4]]]], {"grill": [1, None]}],
                     [[["late", 5, 50, [["bar", 3]]], ["ok", 0, 40, [["bar", 3]]]], {"bar": [1, 5]}]],
    "loyalty_ledger": [[[[0, "earn", 100], [5, "earn", 1000], [6, "redeem", 50], [40, "redeem", 5000]], RULES, 45],
                       [[[0, "earn", 600], [1, "earn", 100], [2, "redeem", 20]], RULES, 3],
                       [[[0, "earn", 100], [29, "redeem", 100], [30, "earn", 10]], RULES, 30]],
    "inventory_alloc": [[{"a": 3, "b": 2, "c": 5}, {"a": ["b"]}, [["o1", 1, [["a", 4]], False], ["o2", 5, [["a", 2], ["c", 1]], True]]],
                        [{"a": 1, "b": 1}, {"a": ["b"]}, [["p", 0, [["a", 2], ["a", 1]], True], ["q", 0, [["b", 1]], False]]],
                        [{"a": 0, "b": 4}, {"a": ["b"], "b": ["a"]}, [["only", 2, [["a", 3]], True]]]],
    "a1_range": [["'My ''Sheet'!$A$2:C", 100, 26], ["B:b", 10, 26], ["3:2", 10, 26], ["Z9:A1", 10, 26], ["Sheet1!A1", 10, 26], ["A:C5", 10, 26], ["A01", 10, 26]],
    "quote_v2": [[[["burger", 2], ["cola", 3], ["water", 1]], MENU, ["PCT10", "OFF200"], True],
                 [[["burger", 1], ["burger", 1], ["kunafa", 1]], MENU, ["cat:dessert:50"], False],
                 [[["cola", 1]], MENU, ["PCT10", "PCT20"], False],
                 [[["water", 3], ["wrap", 1]], MENU, [" off100 "], True]],
}


def _expect(fn, args):
    try:
        return {"ok": R.ALL[fn](*args)}
    except Exception as e:  # noqa: BLE001 - the reference defines the truth, including its ValueErrors
        return {"exc": type(e).__name__}


# ---- generators ----------------------------------------------------------------------------------------------------------------------------
def _g_cron_next(r):
    def item(lo, hi):
        k = r.random()
        if k < 0.25:
            return "*"
        if k < 0.4:
            return f"*/{r.randint(1, max(2, (hi - lo) // 2))}"
        if k < 0.65:
            return str(r.randint(lo, hi))
        a = r.randint(lo, hi)
        b = r.randint(a, hi)
        return f"{a}-{b}" + (f"/{r.randint(1, 5)}" if r.random() < 0.4 else "")

    def field(lo, hi):
        f = ",".join(item(lo, hi) for _ in range(r.choice([1, 1, 2, 3])))
        return f
    fields = [field(0, 59), field(0, 23), field(1, 31), field(1, 12), field(0, 7)]
    if r.random() < 0.12:
        i = r.randrange(5)
        fields[i] = r.choice(["", "1,,2", "5-3", "*-5", "a", "1-2-3", "99", "-1", "1/2", "*/0", "MON", "?", "٣"])
    expr = " ".join(fields) if r.random() > 0.05 else " ".join(fields[:r.choice([4, 6])])
    y = r.choice([1970, 2000, 2024, 2026, 2028, 2096, 2098, 2099, r.randint(1970, 2099)])
    mo = r.randint(1, 12)
    d = r.randint(1, R._days_in_month(y, mo))
    after = [y, mo, d, r.randint(0, 23), r.randint(0, 59)]
    if r.random() < 0.04:
        after = [y, 2, 30, 0, 0]
    return [expr, after]


def _g_kitchen_plan(r):
    st = {}
    for name in r.sample(["grill", "fry", "bar", "oven"], r.randint(1, 3)):
        st[name] = [r.randint(1, 2), r.choice([None, None, r.randint(0, 40)])]
    names = list(st)
    orders = []
    for i in range(r.randint(1, 6)):
        placed = r.randint(0, 20)
        orders.append([f"o{i}", placed, placed + r.randint(-3, 40), [[r.choice(names), r.randint(1, 9)] for _ in range(r.randint(1, 3))]])
    if r.random() < 0.06:
        orders[0][3][0][0] = "missing"
    if r.random() < 0.04 and len(orders) > 1:
        orders[1][0] = orders[0][0]
    return [orders, st]


def _g_loyalty_ledger(r):
    rules = {"expiry_days": r.choice([5, 10, 30]), "window_days": r.choice([3, 7, 30]), "tiers": [[0, "base", 100], [r.choice([50, 200]), "silver", r.choice([110, 150])], [r.choice([500, 900]), "gold", 200]]}
    day, ev = 0, []
    for _ in range(r.randint(0, 9)):
        day += r.choice([0, 0, 1, 2, 5, 9])
        ev.append([day, r.choice(["earn", "earn", "redeem"]), r.randint(1, 400)])
    at = day + r.choice([0, 1, 4, 10, 40])
    if r.random() < 0.06 and ev:
        ev[-1][0] = max(0, ev[-1][0] - 20)
    return [ev, rules, at]


def _g_inventory_alloc(r):
    skus = ["a", "b", "c", "d"]
    stock = {s: r.randint(0, 6) for s in skus}
    subs = {}
    for s in skus:
        if r.random() < 0.5:
            subs[s] = r.sample([x for x in skus if x != s], r.randint(1, 2))
    orders = []
    for i in range(r.randint(0, 5)):
        orders.append([f"o{i}", r.randint(-1, 3), [[r.choice(skus), r.randint(1, 5)] for _ in range(r.randint(1, 3))], r.random() < 0.5])
    if r.random() < 0.05 and orders:
        orders[0][2][0][0] = "zzz"
    return [stock, subs, orders]


def _g_a1_range(r):
    max_rows, max_cols = r.choice([20, 50, 100, 1000]), r.choice([10, 26, 30, 703])

    def letters(n):
        out = ""
        while n:
            n, rem = divmod(n - 1, 26)
            out = chr(65 + rem) + out
        return out if r.random() < 0.7 else out.lower()

    def dol():
        return "$" if r.random() < 0.2 else ""

    def colno():
        top = max_cols if r.random() < 0.93 else max_cols + r.randint(1, 5)
        return r.choice([r.randint(1, min(top, 30)), r.randint(1, top)])

    def rowno():
        top = max_rows if r.random() < 0.93 else max_rows + r.randint(1, 5)
        return r.randint(1, top)

    def cell():
        return f"{dol()}{letters(colno())}{dol()}{rowno()}"

    def colonly():
        return f"{dol()}{letters(colno())}"

    def rowonly():
        return f"{dol()}{rowno()}"
    shape = r.choice(["cell", "cc", "cc", "cc", "colcol", "colcol", "rowrow", "rowrow", "cellcol", "cellcol", "cellcol", "colcell", "rowcell", "cellrow", "colrow"])
    rng = {"cell": cell, "cc": lambda: cell() + ":" + cell(), "colcol": lambda: colonly() + ":" + colonly(), "rowrow": lambda: rowonly() + ":" + rowonly(),
           "cellcol": lambda: cell() + ":" + colonly(), "colcell": lambda: colonly() + ":" + cell(), "rowcell": lambda: rowonly() + ":" + cell(),
           "cellrow": lambda: cell() + ":" + rowonly(), "colrow": lambda: colonly() + ":" + rowonly()}[shape]()
    k = r.random()
    if k < 0.22:
        rng = r.choice(["Sheet1", "my_tab", "T2", "'My Tab'", "'It''s'", "'a!b'", "'1 x'"]) + "!" + rng
    elif k < 0.27:
        rng = r.choice(["1bad!", "bad name!", "'unterminated!", "''!", "'x'y!"]) + rng
    elif k < 0.31:
        rng = r.choice([" ", ""]) + rng + r.choice([" ", ""]) if r.random() < 0.7 else rng.replace(":", ": ")
    return [rng, max_rows, max_cols]


def _g_quote_v2(r):
    menu = {n: [r.randint(0, 40) * 25, r.choice([0, 5, 15, 20, 20]), r.choice(["food", "drink", "dessert"])] for n in r.sample(["burger", "cola", "water", "wrap", "kunafa", "tea"], r.randint(2, 5))}
    names = list(menu)
    lines = [[r.choice(names), r.randint(1, 5)] for _ in range(r.randint(1, 5))]
    cats = sorted({e[2] for e in menu.values()})

    def coupon():
        k = r.random()
        if k < 0.3:
            return r.choice(["PCT", "pct", " Pct"]) + str(r.randint(1, 50))
        if k < 0.55:
            return r.choice(["OFF", "off"]) + str(r.randint(1, 3000))
        if k < 0.85:
            return f"CAT:{r.choice(cats)}:{r.randint(1, 100)}"
        return r.choice(["PCT51", "PCT0", "OFF0", "CAT:nothing:10", "CAT:food:101", "FREE", "", "PCT1x", "pct٣"])
    coupons = [coupon() for _ in range(r.choice([0, 1, 1, 2, 2]))]
    if r.random() < 0.05:
        lines[0][0] = "nope"
    return [lines, menu, coupons, r.random() < 0.5]


GEN = {fn: globals()["_g_" + fn] for fn in ORDER}

EDGE = {
    "cron_next": [["* * * * *", [2026, 11, 6, 17, 50]], ["* * * * *", [2099, 12, 31, 23, 59]], ["* * * * *", [2099, 12, 31, 23, 58]],
                  ["59 23 31 12 *", [2099, 12, 31, 23, 58]], ["59 23 31 12 *", [2099, 12, 31, 23, 59]], ["0 0 29 2 *", [2096, 3, 1, 0, 0]],
                  ["0 0 29 2 *", [2097, 1, 1, 0, 0]], ["0 0 29 2 *", [2099, 1, 1, 0, 0]], ["0 0 29 2 *", [2100 - 1, 12, 31, 23, 59]],
                  ["0 0 29 2 *", [1999, 1, 1, 0, 0]], ["0 0 29 2 *", [2000, 3, 1, 0, 0]], ["0 0 29 2 *", [2096, 3, 1, 0, 0]],
                  ["0 0 30 2 *", [2026, 1, 1, 0, 0]], ["0 0 31 4,6,9,11 *", [2026, 1, 1, 0, 0]], ["0 0 1 1 *", [2099, 6, 1, 0, 0]], ["* * * * *", [2000, 2, 29, 0, 0]], ["* * * * *", [2000, 2, 30, 0, 0]], ["* * * * *", [1996, 2, 29, 0, 0]], ["* * * * *", [2100 - 1, 2, 29, 0, 0]], ["0 0 1 1 *", [2098, 6, 1, 0, 0]], ["0 0 30 2 1", [2026, 1, 1, 0, 0]],
                  ["0 0 1 * 1", [2026, 11, 1, 0, 0]], ["0 0 1 * 1", [2026, 11, 2, 0, 0]], ["0 0 */2 * 0", [2026, 11, 1, 0, 0]],
                  ["0 0 * * */2", [2026, 11, 1, 0, 0]], ["0 0 1 * *", [2026, 11, 30, 0, 0]], ["0 0 * * 7", [2026, 11, 6, 0, 0]],
                  ["0 0 * * 0", [2026, 11, 6, 0, 0]], ["0 0 * * 5-7", [2026, 11, 7, 0, 0]], ["0 0 * * 0-7", [2026, 11, 7, 0, 0]],
                  ["0 0 * * 7-7", [2026, 11, 7, 0, 0]], ["0 0 * * */7", [2026, 11, 7, 0, 0]], ["0 0 * * 1-7/3", [2026, 11, 3, 0, 0]],
                  ["*/7 */5 * * *", [2026, 11, 6, 23, 56]], ["*/61 * * * *", [2026, 11, 6, 10, 0]], ["5-59/20 * * * *", [2026, 11, 6, 10, 0]],
                  ["10-30/7,45 * * * *", [2026, 11, 6, 10, 0]], ["0 0 */10 */5 *", [2026, 1, 1, 0, 0]], ["0 0 31 */5 *", [2026, 1, 1, 0, 0]],
                  ["0 12 * * 1-5", [2026, 11, 6, 12, 0]], ["0 12 * * 1-5", [2026, 11, 6, 11, 59]], ["15,45 8-10 * * *", [2026, 11, 6, 10, 45]],
                  ["  5   4 *  * 1 ", [2026, 11, 6, 0, 0]], ["5\t4 * * 1", [2026, 11, 6, 0, 0]],
                  ["", [2026, 1, 1, 0, 0]], ["* * * *", [2026, 1, 1, 0, 0]], ["* * * * * *", [2026, 1, 1, 0, 0]], ["1,,2 * * * *", [2026, 1, 1, 0, 0]],
                  ["1, * * * *", [2026, 1, 1, 0, 0]], ["60 * * * *", [2026, 1, 1, 0, 0]], ["* 24 * * *", [2026, 1, 1, 0, 0]],
                  ["* * 0 * *", [2026, 1, 1, 0, 0]], ["* * 32 * *", [2026, 1, 1, 0, 0]], ["* * * 0 *", [2026, 1, 1, 0, 0]],
                  ["* * * 13 *", [2026, 1, 1, 0, 0]], ["* * * * 8", [2026, 1, 1, 0, 0]], ["*/0 * * * *", [2026, 1, 1, 0, 0]],
                  ["5-3 * * * *", [2026, 1, 1, 0, 0]], ["1/2 * * * *", [2026, 1, 1, 0, 0]], ["*-5 * * * *", [2026, 1, 1, 0, 0]],
                  ["MON * * * *", [2026, 1, 1, 0, 0]], ["? * * * *", [2026, 1, 1, 0, 0]], ["1-2-3 * * * *", [2026, 1, 1, 0, 0]],
                  ["+5 * * * *", [2026, 1, 1, 0, 0]], ["٥ * * * *", [2026, 1, 1, 0, 0]], ["1 * * * * ", [2026, 1, 1, 0, 0]],
                  ["* * * * *", [2026, 2, 29, 0, 0]], ["* * * * *", [2024, 2, 29, 23, 59]], ["* * * * *", [1900, 1, 1, 0, 0]],
                  ["* * * * *", [2100, 1, 1, 0, 0]], ["* * * * *", [2026, 13, 1, 0, 0]], ["* * * * *", [2026, 1, 1, 24, 0]],
                  ["* * * * *", [2026, 1, 1, 0, 60]], ["* * * * *", [2026, 1, 1, 0]],
                  ["* * * * *", [2026, 1, 1, 0, True]], ["* * * * *", [2026, 1, 1, 0, 0.5]], [None, [2026, 1, 1, 0, 0]], [5, [2026, 1, 1, 0, 0]]],
    "kitchen_plan": [
        [[["a", 0, 20, [["grill", 10], ["fry", 5]]], ["b", 0, 12, [["grill", 10]]]], {"grill": [1, None], "fry": [1, None]}],
        [[["a", 0, 5, [["g", 3]]], ["b", 0, 5, [["g", 3]]]], {"g": [2, None]}],
        [[["a", 0, 5, [["g", 3]]], ["b", 0, 5, [["g", 3]]], ["c", 0, 5, [["g", 3]]]], {"g": [2, None]}],
        [[["rush", 0, 10, [["g", 5]]], ["early", 0, 11, [["g", 5]]]], {"g": [1, None]}],
        [[["rush", 0, 11, [["g", 5]]], ["early", 0, 11, [["g", 5]]]], {"g": [1, None]}],
        [[["neg", 10, 5, [["g", 5]]], ["x", 0, 3, [["g", 5]]]], {"g": [1, None]}],
        [[["a", 5, 50, [["g", 4]]], ["b", 0, 50, [["g", 4]]]], {"g": [1, None]}],
        [[["a", 5, 50, [["g", 4]]]], {"g": [1, None]}],
        [[["a", 0, 50, [["g", 4], ["h", 4], ["g", 2]]]], {"g": [1, None], "h": [1, None]}],
        [[["a", 0, 50, [["g", 4], ["h", 4]]], ["b", 0, 40, [["h", 4], ["g", 4]]]], {"g": [1, None], "h": [1, None]}],
        [[["a", 0, 50, [["g", 4]]], ["b", 0, 51, [["g", 4]]]], {"g": [1, 4]}],
        [[["a", 0, 50, [["g", 4]]], ["b", 0, 51, [["g", 4]]]], {"g": [1, 5]}],
        [[["a", 0, 50, [["g", 4]]], ["b", 0, 51, [["g", 4]]]], {"g": [1, 0]}],
        [[["a", 0, 50, [["g", 4], ["h", 4]]]], {"g": [1, None], "h": [1, 4]}],
        [[["a", 0, 50, [["g", 4], ["h", 4]]]], {"g": [1, None], "h": [1, 5]}],
        [[["a", 3, 50, [["g", 4]]], ["b", 20, 50, [["g", 4]]]], {"g": [1, 10]}],
        [[["a", 0, 9, [["g", 4], ["g", 4]]], ["b", 0, 9, [["g", 4]]]], {"g": [2, None]}],
        [[["a", 0, 100, [["g", 1]] * 6]], {"g": [3, None]}],
        [[["a", 0, 30, [["g", 7]]], ["b", 2, 30, [["g", 7]]], ["c", 4, 8, [["g", 7]]]], {"g": [1, None]}],
        [[["a", 0, 30, [["g", 7]]], ["b", 2, 12, [["g", 7]]], ["c", 4, 8, [["g", 7]]]], {"g": [1, None]}],
        [[["a", 0, 3, [["g", 7]]]], {"g": [1, None]}],
        [[["a", 1, 3, [["g", 2]]]], {"g": [1, None]}],
        [[["Z", 0, 5, [["g", 5]]], ["A", 0, 11, [["g", 5]]], ["B", 5, 15, [["g", 5]]]], {"g": [1, None]}],
        [[["Z", 0, 5, [["g", 5]]], ["A", 0, 11, [["g", 5]]], ["B", 5, 16, [["g", 5]]]], {"g": [1, None]}],
        [[["a", 0, 3, [["g", 2]]]], {}], [[], {"g": [1, None]}], [[["a", 0, 3, [["g", 2]]]], {"g": [0, None]}], [[["a", 0, 3, [["g", 2]]]], {"g": [1, -1]}],
        [[["a", 0, 3, [["g", 2]]]], {"g": 1}], [[["a", 0, 3, [["g", 2]]]], {"g": [1]}], [[["a", 0, 3, [["g", 2]]], ["a", 1, 3, [["g", 2]]]], {"g": [1, None]}],
        [[["a", 0, 3, []]], {"g": [1, None]}], [[["a", 0, 3, [["g", 0]]]], {"g": [1, None]}], [[["a", 0, 3, [["x", 2]]]], {"g": [1, None]}],
        [[["a", -1, 3, [["g", 2]]]], {"g": [1, None]}], [[["a", 0, -3, [["g", 2]]]], {"g": [1, None]}], [[[1, 0, 3, [["g", 2]]]], {"g": [1, None]}],
        [[["a", 0, 3, [["g", 2, 1]]]], {"g": [1, None]}], [[["a", 0, 3, [["g", True]]]], {"g": [1, None]}], [[["a", True, 3, [["g", 2]]]], {"g": [1, None]}],
        [[["a", 0, 3, [["g", 2]]]], {"g": [True, None]}], [[["a", 0, 3, [["g", 2]]]], {"g": [1, True]}], [[["a", 0, 3]], {"g": [1, None]}],
         [[["a", 0, 3, [["g", 2]]]], None], [None, {"g": [1, None]}]],
    "loyalty_ledger": [
        [[[0, "earn", 100], [5, "earn", 1000], [6, "redeem", 50], [40, "redeem", 5000]], RULES, 45],
        [[[0, "earn", 600], [0, "earn", 100]], RULES, 0], [[[0, "earn", 499], [0, "earn", 1]], RULES, 0], [[[0, "earn", 500], [0, "earn", 100]], RULES, 0],
        [[[0, "earn", 500], [29, "earn", 100]], RULES, 29], [[[0, "earn", 500], [30, "earn", 100]], RULES, 30], [[[0, "earn", 500], [31, "earn", 100]], RULES, 31],
        [[[0, "earn", 100], [29, "redeem", 100]], RULES, 29], [[[0, "earn", 100], [30, "redeem", 1]], RULES, 30], [[[0, "earn", 100]], RULES, 29],
        [[[0, "earn", 100]], RULES, 30], [[[0, "earn", 100]], RULES, 31], [[[0, "earn", 3]], RULES, 0], [[[0, "earn", 1999], [1, "earn", 1]], RULES, 1],
        [[[0, "earn", 2000], [0, "earn", 100]], RULES, 0], [[[0, "earn", 1999], [0, "earn", 100]], RULES, 0], [[[0, "earn", 1]], {"expiry_days": 1, "window_days": 1, "tiers": [[0, "b", 100], [1, "s", 150]]}, 0],
        [[[0, "earn", 1], [0, "earn", 1], [0, "earn", 1]], {"expiry_days": 1, "window_days": 1, "tiers": [[0, "b", 100], [1, "s", 150]]}, 0],
        [[[0, "earn", 10], [1, "earn", 10], [2, "redeem", 15], [3, "redeem", 5], [3, "redeem", 1]], {"expiry_days": 3, "window_days": 5, "tiers": [[0, "b", 100]]}, 3],
        [[[0, "earn", 10], [1, "earn", 10], [2, "redeem", 15], [3, "redeem", 5], [3, "redeem", 1]], {"expiry_days": 3, "window_days": 5, "tiers": [[0, "b", 100]]}, 4],
        [[[0, "earn", 10], [0, "earn", 10], [1, "redeem", 12]], {"expiry_days": 9, "window_days": 5, "tiers": [[0, "b", 100]]}, 1],
        [[[5, "redeem", 1]], RULES, 5], [[], RULES, 0], [[], RULES, 100], [[[0, "earn", 1]], {"expiry_days": 5, "window_days": 5, "tiers": [[0, "b", 100]]}, 0],
        [[[0, "earn", 1]], {"expiry_days": 5, "window_days": 5, "tiers": [[0, "b", 100]]}, 5],
        [[[0, "earn", 7]], {"expiry_days": 5, "window_days": 5, "tiers": [[0, "b", 100], [5, "s", 133]]}, 0],
        [[[0, "earn", 7], [1, "earn", 7]], {"expiry_days": 5, "window_days": 5, "tiers": [[0, "b", 100], [5, "s", 133]]}, 1],
        [[[0, "earn", 1], [0, "earn", 1]], {"expiry_days": 5, "window_days": 5, "tiers": [[0, "b", 100], [1, "s", 150]]}, 0],
        [[[3, "earn", 1], [2, "earn", 1]], RULES, 3], [[[3, "earn", 1]], RULES, 2], [[[0, "earn", 0]], RULES, 0], [[[0, "grant", 5]], RULES, 0],
        [[[0, "earn", True]], RULES, 0], [[[True, "earn", 5]], RULES, 0], [[[0, "earn", 5]], RULES, True], [[[0, "earn", 5]], RULES, -1],
        [[[0, "earn", 5, 1]], RULES, 0], [[[0, "earn"]], RULES, 0],
        [[[0, "earn", 5]], {"expiry_days": 0, "window_days": 5, "tiers": [[0, "b", 100]]}, 0], [[[0, "earn", 5]], {"expiry_days": 5, "window_days": 0, "tiers": [[0, "b", 100]]}, 0],
        [[[0, "earn", 5]], {"expiry_days": 5, "window_days": 5, "tiers": []}, 0], [[[0, "earn", 5]], {"expiry_days": 5, "window_days": 5, "tiers": [[1, "b", 100]]}, 0],
        [[[0, "earn", 5]], {"expiry_days": 5, "window_days": 5, "tiers": [[0, "b", 99]]}, 0], [[[0, "earn", 5]], {"expiry_days": 5, "window_days": 5, "tiers": [[0, "b", 100], [0, "s", 110]]}, 0],
        [[[0, "earn", 5]], {"expiry_days": 5, "window_days": 5, "tiers": [[0, "b", 100], [5, "", 110]]}, 0], [[[0, "earn", 5]], {"expiry_days": 5, "window_days": 5}, 0],
        [[[0, "earn", 5]], {"expiry_days": 5, "window_days": 5, "tiers": [[0, "b", 100]], "extra": 1}, 0], [[[0, "earn", 5]], [], 0], [None, RULES, 0], [[[0, "earn", 5]], None, 0]],
    "inventory_alloc": [
        [{"a": 3, "b": 2, "c": 5}, {"a": ["b"]}, [["o1", 1, [["a", 4]], False], ["o2", 5, [["a", 2], ["c", 1]], True]]],
        [{"a": 1, "b": 1}, {"a": ["b"]}, [["p", 0, [["a", 2], ["a", 1]], True], ["q", 0, [["b", 1]], False]]],
        [{"a": 0, "b": 4}, {"a": ["b"], "b": ["a"]}, [["only", 2, [["a", 3]], True]]],
        [{"a": 2}, {}, [["x", 0, [["a", 3]], True]]], [{"a": 2}, {}, [["x", 0, [["a", 3]], False]]], [{"a": 0}, {}, [["x", 0, [["a", 1]], True]]],
        [{"a": 2, "b": 5}, {"a": ["b"]}, [["x", 0, [["a", 4]], False]]], [{"a": 2, "b": 1}, {"a": ["b"]}, [["x", 0, [["a", 4]], True]]],
        [{"a": 2, "b": 1, "c": 9}, {"a": ["b"], "b": ["c"]}, [["x", 0, [["a", 5]], True]]],
        [{"a": 5, "b": 5}, {}, [["lo", 1, [["a", 5]], False], ["hi", 2, [["a", 5]], False], ["eq", 2, [["a", 1]], False]]],
        [{"a": 5, "b": 5}, {}, [["first", 1, [["a", 5]], False], ["second", 1, [["a", 5]], False]]],
        [{"a": 5}, {}, [["neg", -5, [["a", 3]], False], ["zero", 0, [["a", 3]], False]]],
        [{"a": 3, "b": 3}, {"a": ["b"]}, [["x", 0, [["a", 2], ["a", 2]], False]]], [{"a": 3, "b": 1}, {"a": ["b"]}, [["x", 0, [["a", 2], ["a", 3]], True]]],
        [{"a": 3, "b": 1}, {"a": ["b"]}, [["x", 0, [["a", 2], ["a", 3]], False]]], [{"a": 1, "b": 1, "c": 1}, {"a": ["b", "c"]}, [["x", 0, [["a", 3]], False]]],
        [{"a": 1, "b": 1, "c": 1}, {"a": ["c", "b"]}, [["x", 0, [["a", 2]], False]]], [{"a": 1, "b": 0}, {"a": ["b"]}, [["x", 0, [["a", 2]], True]]],
        [{"a": 4}, {}, [["x", 0, [["a", 1], ["a", 1], ["a", 1]], False]]], [{"a": 1, "b": 5}, {"b": ["a"]}, [["x", 0, [["b", 6]], False]]],
        [{"a": 1, "b": 5}, {"b": ["a"]}, [["x", 0, [["b", 7]], False]]], [{"a": 1, "b": 5}, {}, []], [{"b": 0, "a": 1}, {}, [["x", 0, [["a", 1]], False]]],
        [{"a": 1}, {}, [["x", 0, [["a", 1]], True], ["y", 0, [["a", 1]], True]]], [{"a": 1}, {}, [["x", 0, [["a", 1]], True], ["x", 0, [["a", 1]], True]]],
        [{"a": 1}, {"a": ["a"]}, []], [{"a": 1}, {"a": ["z"]}, []], [{"a": 1}, {"z": ["a"]}, []], [{"a": 1, "b": 1}, {"a": ["b", "b"]}, []], [{"a": 1, "b": 1}, {"a": "b"}, []],
        [{}, {}, []], [{"a": -1}, {}, []], [{"a": True}, {}, []], [{"a": 1}, {}, [["x", 0, [], False]]], [{"a": 1}, {}, [["x", 0, [["a", 0]], False]]],
        [{"a": 1}, {}, [["x", 0, [["z", 1]], False]]], [{"a": 1}, {}, [["x", True, [["a", 1]], False]]], [{"a": 1}, {}, [["x", 0, [["a", 1]], 1]]],
        [{"a": 1}, {}, [["x", 0, [["a", True]], False]]], [{"a": 1}, {}, [[1, 0, [["a", 1]], False]]], [{"a": 1}, {}, [["x", 0, [["a", 1, 2]], False]]],
        [{"a": 1}, {}, [["x", 0, [["a", 1]]]]], [{"a": 1}, [], []], [{"a": 1}, {}, None], [None, {}, []], [[["a", 1]], {}, []]],
    "a1_range": [
        ["'My ''Sheet'!$A$2:C", 100, 26], ["B:b", 10, 26], ["3:2", 10, 26], ["Z9:A1", 10, 26], ["Sheet1!A1", 10, 26], ["A1", 1, 1], ["a1", 5, 5], ["$a$1", 5, 5],
        ["B7:D", 10, 26], ["D7:B", 10, 26], ["B7:b", 10, 26], ["A1:A1", 10, 26], ["A:A", 10, 26], ["C:A", 10, 26], ["1:1", 10, 26], ["5:2", 10, 26],
        ["$A:$C", 10, 26], ["$1:$3", 10, 26], ["A$1:$C3", 10, 26], ["$A1:C$3", 10, 26], ["ZZZ1", 10, 18278], ["ZZZ1", 10, 18277], ["AAA1", 10, 703], ["AAA1", 10, 702],
        ["AA1", 10, 27], ["AA1", 10, 26], ["Z1", 10, 26], ["A1", 10, 26], ["A10", 10, 26], ["A11", 10, 26], ["A1:B11", 10, 26], ["A1:AA1", 10, 26], ["1:11", 10, 26],
        ["A:AA", 10, 26], ["A5:AA", 10, 26], ["A11:B", 10, 26], ["Sheet_1!A:B", 10, 26], ["_x!1:2", 10, 26], ["x1!A1", 10, 26], ["1x!A1", 10, 26], ["Sh eet!A1", 10, 26],
        ["'Sh eet'!A1", 10, 26], ["'It''s'!A1", 10, 26], ["'a!b'!A1", 10, 26], ["''''!A1", 10, 26], ["''!A1", 10, 26], ["'x'A1", 10, 26], ["'x'!", 10, 26],
        ["'x", 10, 26], ["'x'y'!A1", 10, 26], ["'x''", 10, 26], ["Sheet1!", 10, 26], ["!A1", 10, 26], ["S!A1!B2", 10, 26], ["Sheet-1!A1", 10, 26],
        ["A", 10, 26], ["7", 10, 26], ["A:5", 10, 26], ["5:A", 10, 26], ["A:B2", 10, 26], ["1:B2", 10, 26], ["A1:2", 10, 26], ["A:2", 10, 26], ["2:B", 10, 26],
        ["A1:B2:C3", 10, 26], ["A1:", 10, 26], [":A1", 10, 26], [":", 10, 26], ["", 10, 26], ["A1 ", 10, 26], [" A1", 10, 26], ["A1: B2", 10, 26], ["A 1", 10, 26],
        ["A0", 10, 26], ["A00", 10, 26], ["A07", 10, 26], ["0:5", 10, 26], ["05:7", 10, 26], ["AAAA1", 10, 26], ["A-1", 10, 26], ["A1.5", 10, 26], ["$$A1", 10, 26],
        ["A$$1", 10, 26], ["A1$", 10, 26], ["$", 10, 26], ["$:$", 10, 26], ["Ａ1", 10, 26], ["٣", 10, 26], ["A١", 10, 26], ["é1", 10, 26],
        [None, 10, 26], [5, 10, 26], ["A1", 0, 26], ["A1", 10, 0], ["A1", True, 26], ["A1", 10, True], ["A1", 10.5, 26], ["A1", "10", 26], ["A1", -1, 26]],
    "quote_v2": [
        [[["burger", 2], ["cola", 3], ["water", 1]], MENU, ["PCT10", "OFF200"], True], [[["burger", 1], ["burger", 1], ["kunafa", 1]], MENU, ["cat:dessert:50"], False],
        [[["cola", 1]], MENU, ["PCT10", "PCT20"], False], [[["water", 3], ["wrap", 1]], MENU, [" off100 "], True], [[["cola", 1]], MENU, [], False], [[["cola", 1]], MENU, [], True],
        [[["cola", 3]], MENU, [], True], [[["burger", 1]], MENU, ["PCT50"], False], [[["burger", 1]], MENU, ["PCT51"], False], [[["burger", 1]], MENU, ["PCT0"], False],
        [[["burger", 1]], MENU, ["PCT5"], False], [[["burger", 1]], MENU, ["PCT05"], False], [[["burger", 1]], MENU, ["PCT100"], False], [[["burger", 1]], MENU, ["PCT1"], False],
        [[["burger", 1]], MENU, ["OFF1"], False], [[["burger", 1]], MENU, ["OFF0"], False], [[["burger", 1]], MENU, ["OFF999999"], False], [[["burger", 1]], MENU, ["off2500"], False],
        [[["burger", 1]], MENU, ["OFF2501"], True], [[["burger", 1], ["cola", 1]], MENU, ["CAT:food:100"], False], [[["burger", 1]], MENU, ["CAT:food:100"], True],
        [[["x", 1]], {"x": [3, 20, "f"]}, [], False], [[["x", 1]], {"x": [9, 20, "f"]}, [], False], [[["x", 1], ["y", 1]], {"x": [3, 20, "f"], "y": [15, 20, "f"]}, [], False],
        [[["x", 3]], {"x": [1, 20, "f"]}, [], False], [[["x", 1]], {"x": [3, 25, "f"]}, [], False], [[["x", 1], ["y", 2]], {"x": [3, 20, "f"], "y": [3, 20, "f"]}, ["OFF1"], False], [[["burger", 1], ["cola", 1]], MENU, ["CAT:drink:100", "OFF9000"], True],
        [[["burger", 1], ["cola", 1]], MENU, ["CAT:Food:10"], False], [[["burger", 1], ["cola", 1]], MENU, ["CAT:dessert:10"], False], [[["burger", 1]], MENU, ["CAT:nothing:10"], False],
        [[["burger", 1]], MENU, ["CAT:food:0"], False], [[["burger", 1]], MENU, ["CAT:food:101"], False], [[["burger", 1]], MENU, ["CAT:food:010"], False],
        [[["burger", 1]], MENU, ["CAT:food"], False], [[["burger", 1]], MENU, ["CAT::10"], False], [[["burger", 1]], MENU, ["CAT:fo:od:10"], False],
        [[["burger", 1]], MENU, ["cat:food:10", "OFF100"], False], [[["burger", 1]], MENU, ["OFF100", "cat:food:10"], False], [[["burger", 1]], MENU, ["PCT10", "CAT:food:10"], False],
        [[["burger", 1]], MENU, ["OFF100", "OFF200"], False], [[["burger", 1]], MENU, ["PCT10", "PCT10"], False], [[["burger", 1]], MENU, ["PCT10", "OFF100", "OFF50"], False],
        [[["burger", 1]], MENU, ["pct10"], False], [[["burger", 1]], MENU, ["Pct10 "], False], [[["burger", 1]], MENU, ["PCT 10"], False], [[["burger", 1]], MENU, ["PCT1x"], False],
        [[["burger", 1]], MENU, ["pct٣"], False], [[["burger", 1]], MENU, ["FREE"], False], [[["burger", 1]], MENU, [""], False], [[["burger", 1]], MENU, [None], False],
        [[["burger", 1]], MENU, [5], False], [[["burger", 1]], MENU, "PCT10", False], [[["burger", 1]], MENU, None, False],
        [[["burger", 3], ["cola", 5], ["water", 7], ["wrap", 1], ["kunafa", 2]], MENU, ["PCT7"], True], [[["burger", 3], ["cola", 5], ["water", 7], ["wrap", 1], ["kunafa", 2]], MENU, ["CAT:food:33", "OFF777"], False],
        [[["cola", 1], ["water", 1], ["kunafa", 1]], MENU, ["OFF1"], False], [[["cola", 1], ["water", 1], ["kunafa", 1]], MENU, ["OFF2"], False],
        [[["cola", 1], ["water", 1], ["kunafa", 1]], MENU, ["OFF3"], False], [[["cola", 1], ["water", 1], ["kunafa", 1]], MENU, ["OFF1999"], False],
        [[["cola", 1], ["cola", 2], ["cola", 3]], MENU, [], False], [[["cola", 99], ["cola", 99]], MENU, [], False], [[["cola", 99]] * 11, MENU, [], False], [[["cola", 99]] * 10, MENU, [], False], [[["cola", 99]] * 10 + [["cola", 10]], MENU, [], False],
        [[["cola", 99]] * 10 + [["cola", 9]], MENU, [], False], [[["cola", 99]] * 10 + [["cola", 11]], MENU, [], False],
        [[["cola", 100]], MENU, [], False], [[["cola", 0]], MENU, [], False], [[["cola", True]], MENU, [], False], [[["cola", 1.5]], MENU, [], False], [[["nope", 1]], MENU, [], False],
        [[[5, 1]], MENU, [], False], [[["cola"]], MENU, [], False], [[["cola", 1, 1]], MENU, [], False], [[], MENU, [], False], [None, MENU, [], False],
        [[["cola", 1]], {}, [], False], [[["cola", 1]], None, [], False], [[["cola", 1]], {"cola": [500, 5]}, [], False], [[["cola", 1]], {"cola": [500, 7, "drink"]}, [], False],
        [[["cola", 1]], {"cola": [-1, 5, "drink"]}, [], False], [[["cola", 1]], {"cola": [500, 5, ""]}, [], False], [[["cola", 1]], {"cola": [500, 5, "a:b"]}, [], False],
        [[["cola", 1]], {"cola": [500, True, "drink"]}, [], False], [[["cola", 1]], {"cola": [True, 5, "drink"]}, [], False], [[["cola", 1]], {"cola": [500.5, 5, "drink"]}, [], False],
         [[["cola", 1]], MENU, [], 1], [[["cola", 1]], MENU, [], None],
        [[["cola", 1]], {"cola": [0, 5, "drink"]}, ["PCT10"], True], [[["cola", 1]], {"cola": [0, 5, "drink"]}, ["OFF10"], False],
        [[["cola", 1], ["water", 1]], {"cola": [1, 15, "x"], "water": [1, 15, "x"]}, ["OFF1"], False], [[["cola", 1], ["water", 1]], {"cola": [1, 15, "x"], "water": [1, 15, "x"]}, ["PCT50"], False],
        [[["cola", 3], ["water", 3], ["wrap", 3]], {"cola": [1, 5, "x"], "water": [1, 5, "x"], "wrap": [1, 5, "x"]}, ["OFF1"], False],
        [[["cola", 3], ["water", 3], ["wrap", 3]], {"cola": [1, 5, "x"], "water": [1, 5, "x"], "wrap": [1, 5, "x"]}, ["OFF2"], False],
        [[["cola", 1], ["water", 1]], {"cola": [7, 5, "x"], "water": [3, 15, "x"]}, ["OFF4"], False], [[["cola", 1], ["water", 1]], {"cola": [3, 5, "x"], "water": [7, 15, "x"]}, ["OFF3"], False]],
}


def hidden_inputs(fn, n_random=60, seed=20261201):
    """Edge cases first, then seeded random inputs. Duplicates are dropped; every expectation comes from the reference."""
    r = random.Random(f"{seed}:{fn}:hidden")
    seen, out = set(), []
    for args in EDGE[fn] + [GEN[fn](r) for _ in range(n_random * 4)]:
        k = repr(args)
        if k in seen:
            continue
        seen.add(k)
        out.append(args)
        if len(out) >= len(EDGE[fn]) + n_random:
            break
    return out


def extra_inputs(fn, n=50, seed=777):
    """Inputs for the pyramid's differential voting (visible to it, so they must differ from the hidden suite)."""
    r = random.Random(f"{seed}:{fn}:extra")
    hidden = {repr(a) for a in hidden_inputs(fn)}
    out, seen = [], set()
    while len(out) < n:
        a = GEN[fn](r)
        if repr(a) not in hidden and repr(a) not in seen:
            seen.add(repr(a))
            out.append(a)
    return out


def expected_for(fn, args):
    return _expect(fn, args)
