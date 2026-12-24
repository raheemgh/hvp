"""BOLTANE-ORDERS: unit definitions (spec text, golden examples, hidden-test generators).

One source of truth. `build_bench.py` turns this into pilot task files, hidden suites and the prompt sent to other AI models.
Everything a model sees is in SPEC + GOLDEN; the hidden inputs are never shown.
"""
import random

import reference as R

ALLOWED_IMPORTS = ["re", "math", "itertools", "functools", "collections", "bisect", "string"]

# ---- shared rule texts (repeated verbatim inside every spec that needs them: a pyramid unit sees only its own spec) ----------------------
PARSE_RULES = (
    "Parsing one order line: first replace Arabic-Indic digits (U+0660..U+0669) and Extended Arabic-Indic digits (U+06F0..U+06F9) by the ASCII digits "
    "of the same value anywhere in the line. Split the line into tokens on whitespace (str.split()). A 'quantity token' is a token that is entirely one of: "
    "digits only ('3'), digits followed by one marker ('3x', '3X', '3×'), or one marker followed by digits ('x3', 'X3', '×3'); the markers are the characters "
    "x, X and ×. Examine the FIRST token: if it is a quantity token, its number is the quantity and the remaining tokens are the rest; otherwise examine the "
    "LAST token: if it is a quantity token, its number is the quantity and the tokens before it are the rest; otherwise the quantity is 1 and all tokens are "
    "the rest. When the quantity token that was used consisted of digits only, a rest token that is exactly one marker and sits right next to it (the first "
    "rest token when the quantity token was first, the last rest token when it was last) is dropped. The item name is the rest tokens joined with single "
    "spaces, converted to lower case. ValueError for: a line that is not a str; no tokens at all; an empty rest (nothing is left for the name); a quantity "
    "outside 1..99.")

PRICE_RULES = (
    "Cart pricing: money is an int number of minor units (e.g. halalas). lines is a list of [name, qty] pairs; prices maps an item name to its unit price "
    "(int >= 0) and every price already INCLUDES VAT; coupon is None or a string; vat_percent is an int >= 0. Raise ValueError if vat_percent is not an int "
    ">= 0, if a qty is not an int >= 1, if a name is not a key of prices, or if lines is empty (a bool never counts as an int). Lines with the same name are "
    "merged by adding their quantities before anything else. subtotal = sum(price * merged qty). Coupon (strip surrounding whitespace first; the keyword part "
    "is case-insensitive): 'PCT<n>' with n written as 1 to 3 digits and 1 <= n <= 100 gives discount = subtotal * n // 100 (rounded down); 'OFF<m>' (m digits) "
    "gives discount = min(m, subtotal); 'BOGO:<item>' (the text after the colon is the item name, compared case-sensitively and not stripped further; it must "
    "be a key of prices, otherwise ValueError) makes every second unit of that item free: discount = (merged qty of that item // 2) * its price, and 0 if the "
    "item is not in the cart. Any other coupon string, or n outside 1..100, raises ValueError. total = subtotal - discount. The VAT contained in total is "
    "total * vat_percent / (100 + vat_percent) rounded to the nearest integer, exact halves rounding UP. Result: a dict with the keys 'subtotal', 'discount', "
    "'total', 'vat' and 'net', where net = total - vat.")

FEE_RULES = (
    "Delivery fee: distance_km is an int or float >= 0 (not a bool, not NaN); subtotal is an int >= 0 in minor units; hour is an int 0..23; is_member is a "
    "bool; anything else raises ValueError (a bool is never accepted where an int is expected). Base fee by distance: up to and including 2 km -> 500; up to "
    "and including 5 km -> 800; up to and including 10 km -> 1500; more than 10 km -> ValueError. Surge hours are the hours 12, 13, 19, 20 and 21: during "
    "surge the fee is multiplied by 1.2 and then rounded UP to the next multiple of 50 (an exact multiple stays as it is). Members: the fee is then capped at "
    "700. Free delivery: when subtotal is at least 10000, or at least 15000 during surge hours, the fee is 0. Apply the steps in this order: base, surge, "
    "member cap, free delivery. The result is an int.")

OPEN_RULES = (
    "Opening hours: hours is a dict whose keys are the strings '0'..'6' (0 = Monday ... 6 = Sunday) and whose values are lists of spans [open, close], both "
    "in minutes since midnight (open in 0..1439, close in 0..1440). A weekday that is missing or has an empty list has no spans of its own. A span with "
    "close > open covers the minutes open <= m < close of that same weekday. A span with close <= open crosses midnight: it covers the minutes m >= open of "
    "its own weekday AND the minutes m < close of the NEXT weekday (Sunday spills into Monday). So [1080, 120] is 18:00 to 02:00 the next day, [1080, 0] is "
    "18:00 to midnight, and [600, 600] is a full 24 hours starting at 10:00. Spans may overlap; a moment is open when at least one span covers it. ValueError "
    "if hours is not a dict, has a key outside '0'..'6', or contains an invalid span anywhere (not a list of two ints with 0 <= open <= 1439 and "
    "0 <= close <= 1440), even on a weekday that is not being asked about; ValueError if weekday is not an int in 0..6 or minute is not an int in 0..1439.")

SPEC = {
    "normalize_digits": (
        "normalize_digits(text) returns text with Arabic digits converted to ASCII. Every character in the Arabic-Indic range U+0660..U+0669 and in the "
        "Extended Arabic-Indic range U+06F0..U+06F9 is replaced by the ASCII digit of the same value. The Arabic decimal separator U+066B is replaced by '.', "
        "and the Arabic thousands separator U+066C is removed. Every other character is left exactly as it is (ASCII digits, spaces, Latin and Arabic "
        "letters, punctuation, newlines). ValueError if text is not a str."),
    "parse_item_line": (
        "parse_item_line(line) reads ONE line of a customer's WhatsApp order and returns [quantity, item_name] (a list with an int and a str). " + PARSE_RULES),
    "price_cart": "price_cart(lines, prices, coupon, vat_percent) prices a customer's cart. " + PRICE_RULES,
    "delivery_fee": "delivery_fee(distance_km, subtotal, hour, is_member) returns the delivery fee for an order. " + FEE_RULES,
    "is_open": "is_open(hours, weekday, minute) returns True when the restaurant is open at that weekday and minute, otherwise False. " + OPEN_RULES,
    "next_open": (
        "next_open(hours, weekday, minute) returns [weekday, minute] of the earliest moment at which the restaurant is open, starting with the given moment "
        "itself and then moving forward one minute at a time (minute 1439 is followed by minute 0 of the next weekday, and Sunday is followed by Monday), "
        "looking at most 7*24*60 - 1 minutes ahead of the given moment (that is, the candidates are the given moment plus 0 .. 10079 minutes). If the "
        "restaurant is open right now it returns the given weekday and minute. If no candidate is open it returns None. " + OPEN_RULES),
    "merge_slots": (
        "merge_slots(slots, min_gap) merges booking slots. slots is a list of [start, end] pairs in minutes since midnight with 0 <= start < end <= 1440 "
        "(ints; otherwise ValueError); min_gap is an int >= 0 (otherwise ValueError); slots not a list is a ValueError. Sort the slots by (start, end). Walk "
        "through them in that order keeping a current merged slot: the next slot is merged into it when next.start - current.end <= min_gap (the difference "
        "is negative or zero when they overlap or touch), and then current.end becomes max(current.end, next.end); otherwise the current slot is finished and "
        "the next slot becomes the current one. Return the list of merged [start, end] lists in ascending order (an empty list for no slots)."),
    "dedupe_events": (
        "dedupe_events(events, window) removes duplicate webhook deliveries. events is a list of [id, t] pairs in the order they arrived, where id is a str "
        "and t an int number of seconds (arrival order is not necessarily time order); window is an int >= 0. Anything else is a ValueError. Process the "
        "events in arrival order, remembering for every id the t of the most recently KEPT event with that id. An event is a duplicate, and is dropped, when its "
        "id has been kept before and abs(t - remembered t) <= window; a dropped event does not change what is remembered. Every other event is kept and becomes "
        "the remembered t for its id. Return the list of indexes (positions in events) of the kept events, ascending."),
    "loyalty_points": (
        "loyalty_points(orders, today) computes a customer's loyalty points. orders is a list of [day, amount] pairs where day is an int day number and "
        "amount an int >= 0 in minor units; today is an int day number (anything else is a ValueError). Only orders from the last 90 days count: those with "
        "0 <= today - day <= 89 (orders in the future or older are ignored; they are still validated). Every counted order earns amount // 100 points, plus a "
        "bonus of 50 points when its amount is at least 20000. Let n be the number of counted orders. The tier is 'bronze' when n <= 3, 'silver' when n is "
        "4 to 9, and 'gold' when n >= 10; the tier multiplies the sum of the points by 1, 1.5 and 2 respectively, rounded down to an int. Return "
        "[points, tier]."),
    "schedule_slots": (
        "schedule_slots(orders, slot_minutes, capacity) assigns kitchen pickup slots. orders is a list of [id, ready] pairs (id a str, ready an int >= 0, the "
        "minute at which the order is ready); slot_minutes is an int >= 1 and capacity an int >= 1 (anything else is a ValueError). Slots start at multiples of "
        "slot_minutes. Handle the orders IN THE GIVEN ORDER; each order goes to the earliest slot whose start is >= its ready minute and that has fewer than "
        "capacity orders already assigned; a ready minute that is exactly a multiple of slot_minutes can use the slot starting at that minute. Return a list "
        "of [id, slot_start] pairs in the same order as orders."),
}
SPEC["quote_order"] = (
    "quote_order(text, menu, coupon, distance_km, hour, is_member) turns a customer's WhatsApp message into a price quote for a restaurant. Money is an int "
    "number of minor units. menu maps a lower-case item name to its unit price (an int >= 0, VAT included). The VAT rate is fixed at 15 percent. Argument "
    "errors: raise ValueError if text is not a str, menu is not a dict, or distance_km, hour or is_member are invalid as described in the delivery rules "
    "below (a negative or NaN distance, an hour outside 0..23, is_member not a bool, a bool where a number is expected). Otherwise the function NEVER raises: "
    "problems with the order are returned as a dict with 'ok': False. Steps, in this exact order. (1) Split text into lines on '\\n' after deleting every "
    "'\\r'; lines are numbered from 1; blank lines (only whitespace) are skipped but still count in the numbering. (2) Go through the non-blank lines from top "
    "to bottom: parse the line with the line rules below; if that raises, return {'ok': False, 'error': 'bad_line', 'line': <its number>}; then look the "
    "item name up in menu and if it is missing return {'ok': False, 'error': 'unknown_item', 'item': <the name>}. The first problem found ends the function. "
    "(3) If there was no non-blank line return {'ok': False, 'error': 'empty'}. (4) Price the cart with the cart rules below, using the parsed [name, qty] "
    "pairs, menu as prices, coupon and vat_percent 15; if the cart rules raise ValueError (an invalid coupon, or a BOGO item that is not on the menu) "
    "return {'ok': False, 'error': 'bad_coupon'}. (5) If distance_km is greater than 10 return {'ok': False, 'error': 'out_of_range'}. (6) The delivery fee "
    "comes from the delivery rules, using distance_km, the cart TOTAL after discount (VAT included) as the subtotal, hour and is_member; delivery gets no "
    "coupon discount and carries no VAT. On success return {'ok': True, 'items': [[name, qty, line_total], ...], 'subtotal': ..., 'discount': ..., 'vat': ..., "
    "'delivery': <fee>, 'total_due': <total after discount + fee>} where items has one entry per distinct item name with the quantities merged, sorted by name "
    "in ascending code point order, line_total = menu[name] * qty; subtotal, discount and vat come from the cart rules (vat is the VAT contained in the "
    "total after discount; delivery is not part of it). " + PARSE_RULES + " " + PRICE_RULES + " " + FEE_RULES)

PARAMS = {
    "normalize_digits": ["text"], "parse_item_line": ["line"], "price_cart": ["lines", "prices", "coupon", "vat_percent"],
    "delivery_fee": ["distance_km", "subtotal", "hour", "is_member"], "is_open": ["hours", "weekday", "minute"],
    "next_open": ["hours", "weekday", "minute"], "merge_slots": ["slots", "min_gap"], "dedupe_events": ["events", "window"],
    "loyalty_points": ["orders", "today"], "schedule_slots": ["orders", "slot_minutes", "capacity"],
    "quote_order": ["text", "menu", "coupon", "distance_km", "hour", "is_member"],
}
DIFFICULTY = {"normalize_digits": 0.15, "parse_item_line": 0.5, "price_cart": 0.65, "delivery_fee": 0.5, "is_open": 0.7, "next_open": 0.8,
              "merge_slots": 0.45, "dedupe_events": 0.5, "loyalty_points": 0.5, "schedule_slots": 0.5, "quote_order": 0.9}
ORDER = list(PARAMS)

MENU = {"burger": 2500, "cola": 500, "fries": 800, "shawarma wrap": 1800, "7up": 450, "شاورما دجاج": 2200, "falafel": 1200}
PRICES = {"burger": 2500, "cola": 500, "fries": 800, "wrap": 1800, "salad": 1250}

# ---- golden examples (visible to every model). Expected values are computed by the reference ---------------------------------------------
GOLDEN = {
    "normalize_digits": [["٣٥٫٥٠"], ["Total: ١٬٢٠٠ SAR"], ["room ۱۲۳ / floor 4"], ["abc"], [5]],
    "parse_item_line": [["2 x burger"], ["Cola 3"], ["٣× شاورما دجاج"], ["7up"], ["fries x 0"]],
    "price_cart": [
        [[["burger", 2], ["cola", 1]], PRICES, "PCT10", 15], [[["burger", 3]], PRICES, "BOGO:burger", 15],
        [[["wrap", 1], ["wrap", 2]], PRICES, None, 0], [[["cola", 2]], PRICES, "OFF5000", 15], [[["cola", 1]], PRICES, "SAVE5", 15]],
    "delivery_fee": [[1.5, 3000, 15, False], [4, 3000, 20, False], [4, 3000, 20, True], [3, 12000, 20, False], [12, 100, 15, False]],
    "is_open": [
        [{"0": [[600, 1380]]}, 0, 600], [{"0": [[600, 1380]]}, 0, 1380], [{"4": [[1080, 120]]}, 5, 60], [{"4": [[1080, 120]]}, 5, 120],
        [{"6": [[600, 600]]}, 0, 599]],
    "next_open": [
        [{"0": [[600, 1380]]}, 0, 1380], [{"4": [[1080, 120]]}, 4, 0], [{}, 2, 100], [{"1": [[600, 660]]}, 1, 661]],
    "merge_slots": [[[[60, 120], [100, 180], [300, 360]], 0], [[[0, 60], [60, 90]], 0], [[[0, 60], [70, 90]], 10], [[[0, 60], [70, 90]], 9], [[], 5]],
    "dedupe_events": [
        [[["a", 0], ["a", 5], ["b", 6], ["a", 12]], 6], [[["a", 0], ["a", 5], ["a", 10]], 6], [[["x", 100], ["x", 90], ["x", 80]], 10],
        [[["x", 1], ["x", 1]], 0]],
    "loyalty_points": [
        [[[100, 5000], [50, 25000]], 100], [[], 10], [[[10, 1000], [11, 1000], [12, 1000], [13, 1000]], 20], [[[0, 20000]], 90], [[[0, 20000]], 89]],
    "schedule_slots": [
        [[["a", 0], ["b", 3], ["c", 3]], 5, 1], [[["a", 10], ["b", 10], ["c", 10]], 10, 2], [[["a", 7], ["b", 1]], 5, 2], [[["a", 1]], 0, 1]],
    "quote_order": [
        ["2 burger\ncola x1", MENU, None, 3.2, 15, False], ["burger\n\n  zzz\nfries", MENU, None, 3, 15, False],
        ["٢ شاورما دجاج", MENU, "PCT10", 1, 10, True], ["", MENU, None, 1, 10, False], ["3 falafel", MENU, "BOGO:falafel", 12, 10, False]],
}


def _expect(fn, args):
    try:
        return {"ok": R.ALL[fn](*args)}
    except Exception as e:  # noqa: BLE001 - the reference defines the truth, including its ValueErrors
        return {"exc": type(e).__name__}


# ---- generators ----------------------------------------------------------------------------------------------------------------------------
NAMES = ["burger", "cola", "fries", "shawarma wrap", "7up", "falafel", "شاورما دجاج", "wrap", "salad", "x", "box"]


def _g_normalize_digits(r):
    pool = list("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹٫٬0123456789 .,abcXYZ-") + ["ش", "\n", "ر", "١٢", "SAR"]
    return ["".join(r.choice(pool) for _ in range(r.randint(0, 14)))]


def _g_parse_item_line(r):
    q = r.choice(["1", "2", "3", "10", "99", "٣", "۴", "0", "100", "12"])
    nm = r.choice(NAMES)
    form = r.choice(["{q} {n}", "{q}x {n}", "{q} x {n}", "{q}× {n}", "x{q} {n}", "×{q} {n}", "{n} {q}", "{n} x{q}", "{n} x {q}", "{n} ×{q}", "{n} {q}x",
                     "{n}", "  {n}  ", "{q}", "{q} x", "{n} x", "{q} {q}", "{q} x {q}", "{n} {q} {q}", "X{q} {n} extra", "{N} {q}", "{q}  {n}   "])
    return [form.format(q=q, n=nm, N=nm.upper())]


def _g_price_cart(r):
    names = list(PRICES)
    lines = [[r.choice(names), r.choice([1, 1, 2, 3, 4, 5, 9])] for _ in range(r.randint(1, 4))]
    coupon = r.choice([None, None, "PCT10", "pct25", " PCT100 ", "OFF500", "off99999", "OFF0", "BOGO:" + r.choice(names), "bogo:" + r.choice(names), "PCT0",
                       "PCT101", "FREE", "BOGO:Burger", "PCT5"])
    return [lines, PRICES, coupon, r.choice([0, 5, 15, 15, 20, 60, 100])]


def _g_delivery_fee(r):
    return [r.choice([0, 1, 2, 2.0, 2.01, 3.5, 5, 5.0, 5.01, 7.5, 10, 10.0, 10.01, 12, round(r.uniform(0, 11), 2)]),
            r.choice([0, 100, 9999, 10000, 12000, 14999, 15000, 20000, r.randint(0, 20000)]), r.randint(0, 23), r.random() < 0.5]


def _rand_hours(r):
    h = {}
    for d in range(7):
        if r.random() < 0.7:
            spans = []
            for _ in range(r.randint(1, 3)):
                o = r.choice([0, 360, 600, 720, 900, 1080, 1200, 1439, r.randint(0, 1439)])
                c = r.choice([0, 120, 300, 660, 780, 1380, 1439, 1440, o, r.randint(0, 1440)])
                spans.append([o, c])
            h[str(d)] = spans
    return h


def _g_is_open(r):
    return [_rand_hours(r), r.randint(0, 6), r.choice([0, 59, 60, 119, 120, 599, 600, 1079, 1080, 1379, 1380, 1439, r.randint(0, 1439)])]


def _g_merge_slots(r):
    sl = []
    for _ in range(r.randint(0, 6)):
        s = r.randint(0, 1400)
        sl.append([s, min(1440, s + r.randint(1, 120))])
    return [sl, r.choice([0, 0, 1, 5, 10, 30, 60])]


def _g_dedupe_events(r):
    ev = [[r.choice(["a", "b", "c"]), r.randint(0, 40)] for _ in range(r.randint(0, 10))]
    return [ev, r.choice([0, 1, 3, 5, 10, 20])]


def _g_loyalty_points(r):
    today = r.randint(100, 200)
    orders = [[today - r.choice([0, 1, 30, 88, 89, 90, 91, 150, -1, -5, r.randint(-3, 120)]), r.choice([0, 99, 100, 150, 19999, 20000, 25050, r.randint(0, 40000)])]
              for _ in range(r.randint(0, 13))]
    return [orders, today]


def _g_schedule_slots(r):
    return [[[r.choice("abcdef") + str(i), r.choice([0, 1, 4, 5, 6, 9, 10, 11, r.randint(0, 60)])] for i in range(r.randint(0, 9))],
            r.choice([1, 5, 10, 15]), r.choice([1, 1, 2, 3])]


def _g_quote_order(r):
    lines = []
    for _ in range(r.randint(0, 5)):
        lines.append(r.choice(["", "   ", r.choice(["2", "1", "3", "٤", "10"]) + r.choice([" ", "x ", " x ", "× "]) + r.choice(list(MENU) + ["zzz", "Burger", "COLA"]),
                               r.choice(list(MENU) + ["pizza"]) + r.choice([" 2", " x3", ""]), "0 burger", "x", "5"]))
    text = r.choice(["\n", "\r\n", "\n\n"]).join(lines)
    coupon = r.choice([None, None, "PCT10", "OFF1000", "BOGO:burger", "BOGO:cola", "BOGO:nothing", "bad", "PCT100"])
    return [text, MENU, coupon, r.choice([0, 1.5, 2, 4, 5.5, 9.99, 10, 10.5, 20]), r.choice([10, 12, 13, 14, 19, 21, 22, 3]), r.random() < 0.5]


_g_next_open = _g_is_open
GEN = {fn: globals()["_g_" + fn] for fn in ORDER}

# ---- hand-written edge inputs for the hidden suites -----------------------------------------------------------------------------------------
H1 = {"0": [[600, 1380]], "1": [[600, 1380]], "4": [[780, 1440]], "5": [[780, 180]], "6": [[780, 1380]]}
H2 = {"0": [[1080, 120], [600, 700]], "6": [[1200, 300]]}
EDGE = {
    "normalize_digits": [[""], ["٠١٢٣٤٥٦٧٨٩"], ["۰۱۲۳۴۵۶۷۸۹"], ["12٣"], ["٣٫٥"], ["١٬٠٠٠٬٠٠٠"], ["٫"], ["٬"], ["a٬b"], ["Price: ٢٥٫٧٥ SAR"], ["١\nr\n٢"],
                         ["٣.٥ ٣,٥"], [None], [["٣"]], ["٠٠٧"], ["١٢٣٬٤٥٦٫٧٨"]],
    "parse_item_line": [[s] for s in [
        "burger", "  burger  ", "2 burger", "2x burger", "2 x burger", "2× burger", "×2 burger", "x2 burger", "burger 2", "burger x2", "burger x 2", "burger ×2",
        "burger 2x", "burger x", "2", "x2", "1 x", "0 burger", "100 burger", "99 burger", "٣ burger", "burger ٣", "٧up", "2 7up", "Shawarma  Wrap 2", "BURGER X 3",
        "2 X", "3 3", "3 x 3", "burger 2 3", "x 2 burger", "2x", "burger x2 extra", "", "   ", "\t2\tburger\t", "1 X cola", "cola × 5", "cola 5 ×", "5 5 5",
        "×", "x", "10 x×", "7 7up", "x7 7up", "۳ falafel", "falafel ۳×", "Falafel X۰", "99x", "1×"]] + [[5], [None]],
    "price_cart": [
        [[["burger", 1]], PRICES, None, 15], [[["burger", 1], ["burger", 3]], PRICES, "BOGO:burger", 15], [[["burger", 1]], PRICES, "BOGO:burger", 15],
        [[["burger", 2]], PRICES, "BOGO:Burger", 15], [[["burger", 2]], PRICES, "bogo:burger", 15], [[["burger", 5], ["cola", 1]], PRICES, "BOGO:cola", 15],
        [[["burger", 2]], PRICES, "BOGO:salad", 15], [[["burger", 2]], PRICES, "BOGO:pizza", 15], [[["cola", 1]], PRICES, "PCT100", 15],
        [[["cola", 1]], PRICES, "PCT101", 15], [[["cola", 1]], PRICES, "PCT0", 15], [[["cola", 1]], PRICES, " pct10 ", 15], [[["cola", 3]], PRICES, "PCT33", 15],
        [[["cola", 1]], PRICES, "OFF9999", 15], [[["cola", 1]], PRICES, "OFF0", 0], [[["cola", 1]], PRICES, "OFF", 15], [[["cola", 1]], PRICES, "PCT", 15],
        [[["cola", 1]], PRICES, "PCT1000", 15], [[["cola", 1]], PRICES, "FREE", 15], [[["cola", 1]], PRICES, "", 15], [[["cola", 1]], PRICES, 5, 15],
        [[["salad", 1]], {"salad": 1}, None, 100], [[["salad", 3]], {"salad": 1}, None, 100], [[["salad", 1]], {"salad": 4}, None, 60],
        [[["salad", 1]], {"salad": 23}, None, 15], [[["pizza", 1]], PRICES, None, 15], [[["cola", 0]], PRICES, None, 15], [[["cola", -1]], PRICES, None, 15],
        [[], PRICES, None, 15], [[["cola", 1]], PRICES, None, -1], [[["cola", 1]], PRICES, None, True], [[["cola", True]], PRICES, None, 15],
        [[["cola", 1]], PRICES, None, 15.5], [[["cola", 2], ["fries", 1]], {"cola": 0, "fries": 0}, "PCT10", 15], [[["wrap", 7]], PRICES, "PCT15", 5],
        [[["wrap", 7]], PRICES, "OFF1799", 20], [[["salad", 9]], PRICES, "PCT100", 0]],
    "delivery_fee": [
        [0, 0, 0, False], [2, 0, 15, False], [2.0000001, 0, 15, False], [5, 0, 15, False], [5.0001, 0, 15, False], [10, 0, 15, False], [10.0001, 0, 15, False],
        [-0.1, 0, 15, False], ["near", 0, 15, False], [1, 9999, 15, False], [1, 10000, 15, False], [1, 10000, 20, False], [1, 14999, 20, False],
        [1, 15000, 20, False], [1, 15000, 12, True], [4, 0, 12, False], [4, 0, 12, True], [8, 0, 21, False], [8, 0, 21, True], [8, 0, 22, False],
        [8, 0, 11, False], [8, 0, 14, False], [8, 0, 18, False], [8, 0, 19, False], [8, 0, 0, True], [1, 0, 13, True], [1, 0, 13, False], [8, 0, 15, True],
        [True, 0, 15, False], [1, True, 15, False], [1, 0, True, False], [1, 0, 15, 1], [1, 0, 24, False], [1, 0, -1, False], [1, -5, 15, False],
        [1.5, 0, 23, True], [3, 14999, 19, True], [10, 15000, 21, True], [10, 14999, 21, True]],
    "is_open": [
        [{}, 0, 0], [H1, 0, 599], [H1, 0, 600], [H1, 0, 1379], [H1, 0, 1380], [H1, 4, 779], [H1, 4, 780], [H1, 4, 1439], [H1, 5, 0], [H1, 5, 179], [H1, 5, 180],
        [H1, 5, 779], [H1, 5, 780], [H1, 6, 0], [H1, 6, 179], [H1, 6, 180], [H2, 0, 1079], [H2, 0, 1080], [H2, 1, 119], [H2, 1, 120], [H2, 0, 650], [H2, 0, 700],
        [H2, 6, 1200], [H2, 0, 299], [H2, 0, 300], [H2, 6, 299], [H2, 6, 300], [{"3": [[600, 600]]}, 3, 599], [{"3": [[600, 600]]}, 3, 600],
        [{"3": [[600, 600]]}, 4, 599], [{"3": [[600, 600]]}, 4, 600], [{"2": [[0, 0]]}, 2, 0], [{"2": [[0, 0]]}, 3, 5], [{"2": [[1080, 0]]}, 3, 0],
        [{"2": [[1080, 0]]}, 2, 1100], [{"6": [[1000, 1440]]}, 0, 0], [{"6": [[1000, 1440]]}, 6, 1439], [{"0": []}, 0, 100], [{"7": [[1, 2]]}, 0, 1],
        [{"0": [[1440, 5]]}, 0, 1], [{"0": [[10, 1441]]}, 0, 1], [{"0": [[-1, 5]]}, 0, 1], [{"0": [[10, 20, 30]]}, 0, 1], [{"0": [[10, 20]], "1": [[5, 99999]]}, 0, 15],
        [{"0": [[True, 20]]}, 0, 15], [H1, 7, 0], [H1, 0, 1440], [H1, -1, 0], [H1, 0, -1], [[], 0, 0], [{"0": [[0, 1440]]}, 0, 1439],
        [{"1": [[600, 1000], [900, 1200], [1100, 1300]]}, 1, 1250]],
    "next_open": [
        [{}, 0, 0], [H1, 0, 599], [H1, 0, 600], [H1, 0, 1380], [H1, 3, 1000], [H1, 4, 0], [H1, 6, 1380], [H1, 6, 1000], [H1, 6, 181],
        [{"1": [[600, 601]]}, 1, 600], [{"1": [[600, 601]]}, 1, 601], [{"1": [[600, 601]]}, 1, 602], [{"1": [[600, 601]]}, 0, 0], [{"1": [[600, 601]]}, 2, 0],
        [{"6": [[1380, 120]]}, 6, 130], [{"6": [[1380, 120]]}, 0, 100], [{"6": [[1380, 120]]}, 0, 121], [{"3": [[600, 600]]}, 2, 600],
        [{"3": [[600, 600]]}, 3, 599], [{"3": [[600, 600]]}, 3, 600], [{"3": [[600, 600]]}, 4, 599], [{"0": [[0, 0]]}, 3, 3], [{"2": [[1080, 0]]}, 2, 0],
        [{"2": [[1080, 0]]}, 3, 5], [{"5": [[1439, 1440]]}, 5, 1439], [{"5": [[1439, 1440]]}, 6, 0], [{"5": [[1439, 1440]]}, 5, 1438],
        [{"0": []}, 0, 0], [{"7": [[1, 2]]}, 0, 0], [{"0": [[1441, 5]]}, 0, 0], [H2, 6, 1199], [H2, 1, 130], [H2, 1, 700], [H2, 2, 0], [H1, 7, 0], [H1, 0, 1440]],
    "merge_slots": [
        [[], 0], [[[0, 1440]], 0], [[[10, 20]], 5], [[[10, 20], [20, 30]], 0], [[[10, 20], [21, 30]], 0], [[[10, 20], [21, 30]], 1], [[[10, 20], [22, 30]], 1],
        [[[30, 40], [10, 20]], 10], [[[30, 40], [10, 20]], 9], [[[10, 50], [20, 30]], 0], [[[10, 50], [20, 60], [55, 58]], 0], [[[0, 10], [20, 30], [40, 50]], 10],
        [[[0, 10], [20, 30], [40, 50]], 9], [[[10, 20], [10, 20]], 0], [[[10, 30], [10, 20]], 0], [[[10, 20], [10, 30]], 0], [[[5, 5]], 0], [[[10, 5]], 0],
        [[[-1, 5]], 0], [[[0, 1441]], 0], [[[0, 10]], -1], [[[0, 10], [1, 2, 3]], 0], [[[0, 10]], True], [[[0, 10.5]], 0], [None, 0], [[[0, 10], [10, 20]], 100],
        [[[100, 200], [0, 50], [60, 90]], 10], [[[100, 200], [0, 50], [60, 90]], 9], [[[0, 1], [2, 3], [4, 5], [6, 7]], 1]],
    "dedupe_events": [
        [[], 0], [[["a", 1]], 5], [[["a", 1], ["a", 1]], 0], [[["a", 1], ["a", 2]], 0], [[["a", 1], ["a", 2]], 1], [[["a", 0], ["a", 6]], 5], [[["a", 0], ["a", 6]], 6],
        [[["a", 0], ["a", 5], ["a", 10]], 6], [[["a", 0], ["a", 5], ["a", 10], ["a", 15]], 6], [[["a", 10], ["a", 0]], 10], [[["a", 10], ["a", 0]], 9],
        [[["a", 10], ["a", 5], ["a", 0]], 5], [[["a", 5], ["b", 5], ["a", 6], ["b", 20], ["a", 7]], 3], [[["a", 0], ["a", 3], ["a", 6], ["a", 9]], 3],
        [[["a", -5], ["a", 5]], 10], [[["a", -5], ["a", 5]], 9], [[["a", 0]], -1], [[[1, 0]], 3], [[["a", "0"]], 3], [[["a", 0, 1]], 3], [[["a", True]], 3],
        [[["a", 1]], True], [None, 3], [[["", 5], ["", 5]], 0], [[["A", 5], ["a", 5]], 0]],
    "loyalty_points": [
        [[], 0], [[], 100], [[[100, 0]], 100], [[[100, 99]], 100], [[[100, 100]], 100], [[[100, 19999]], 100], [[[100, 20000]], 100], [[[11, 5000]], 100],
        [[[10, 5000]], 100], [[[9, 5000]], 100], [[[101, 5000]], 100], [[[100, 5000], [100, 5000], [100, 5000]], 100],
        [[[100, 5000], [100, 5000], [100, 5000], [100, 5000]], 100], [[[100, 150]] * 9, 100], [[[100, 150]] * 10, 100], [[[100, 150]] * 4, 100],
        [[[100, 150]] * 3 + [[1, 99999]] * 20, 100], [[[100, 150]] * 12 + [[1, 99999]], 100], [[[100, 20000]] * 10, 100], [[[100, 101]] * 5, 100],
        [[[100, 300]] * 5, 100], [[[100, -1]], 100], [[[100.5, 10]], 100], [[["100", 10]], 100], [[[100]], 100], [[[100, 10]], "100"], [[[100, 10]], True],
        [None, 100], [[[5, 1000]], 5], [[[-10, 1000]], -10], [[[-100, 1000]], -10], [[[0, 10050]], 89], [[[0, 10050]], 90], [[[-3, 777], [0, 777]], -1]],
    "schedule_slots": [
        [[], 5, 1], [[["a", 0]], 5, 1], [[["a", 1]], 5, 1], [[["a", 5]], 5, 1], [[["a", 4], ["b", 4]], 5, 1], [[["a", 4], ["b", 4], ["c", 4]], 5, 2],
        [[["a", 4], ["b", 4], ["c", 4], ["d", 4], ["e", 4]], 5, 2], [[["a", 10], ["b", 0], ["c", 0]], 10, 1], [[["a", 0], ["b", 0], ["c", 0]], 5, 2],
        [[["a", 7], ["b", 1], ["c", 6], ["d", 5]], 5, 1], [[["a", 1], ["a", 1]], 1, 1], [[["a", 3], ["b", 8], ["c", 4]], 1, 1], [[["a", 3]], 0, 1], [[["a", 3]], 5, 0],
        [[["a", -1]], 5, 1], [[[1, 3]], 5, 1], [[["a", 3.5]], 5, 1], [[["a", 3, 1]], 5, 1], [[["a", 3]], True, 1], [[["a", 3]], 5, True], [None, 5, 1],
        [[["a", 59], ["b", 60], ["c", 61]], 60, 1], [[["a", 59], ["b", 60], ["c", 61]], 60, 2], [[["z", 20], ["y", 0], ["x", 20], ["w", 10]], 10, 1]],
    "quote_order": [
        ["2 burger", MENU, None, 1, 10, False], ["", MENU, None, 1, 10, False], ["  \n \r\n ", MENU, None, 1, 10, False], ["\n\n2 pizza", MENU, None, 1, 10, False],
        ["2 burger\n\nbad bad 0x", MENU, None, 1, 10, False], ["2 pizza\n0 burger", MENU, None, 1, 10, False], ["0 burger\n2 pizza", MENU, None, 1, 10, False],
        ["2 burger\r\n\r\nx", MENU, None, 1, 10, False], ["burger\nburger\nBURGER x2", MENU, None, 1, 10, False], ["burger 2\n2 x cola\ncola", MENU, "PCT10", 3, 15, False],
        ["burger x3", MENU, "BOGO:burger", 3, 15, False], ["burger x3\nburger", MENU, "BOGO:burger", 3, 15, False], ["burger x3", MENU, "BOGO:cola", 3, 15, False],
        ["burger x3", MENU, "BOGO:pizza", 3, 15, False], ["burger x3", MENU, "NOPE", 3, 15, False], ["burger x3", MENU, "NOPE", 30, 15, False],
        ["burger x3", MENU, None, 10, 15, False], ["burger x3", MENU, None, 10.01, 15, False], ["burger x3", MENU, None, 10.01, 15, True],
        ["burger", MENU, None, 10, 19, False], ["burger", MENU, None, 10, 19, True], ["burger x4", MENU, None, 1, 19, False], ["burger x4", MENU, None, 1, 18, False],
        ["burger x4", MENU, "PCT50", 1, 18, False], ["burger x4", MENU, "PCT50", 1, 19, False], ["burger x6", MENU, "PCT10", 1, 19, False],
        ["burger x6", MENU, "PCT10", 1, 18, False], ["cola", MENU, "OFF9999", 1, 18, False], ["cola", MENU, "OFF300", 4, 12, True],
        ["٢ شاورما دجاج\n۳ cola", MENU, None, 4, 13, True], ["falafel ٣", MENU, "off100", 6, 14, False], ["7up\n7up x2\n2 7up", MENU, None, 6, 14, False],
        ["shawarma  wrap 2", MENU, None, 6, 21, False], ["Shawarma Wrap x2\nSHAWARMA WRAP", MENU, "BOGO:shawarma wrap", 6, 22, False],
        ["burger", MENU, None, -1, 10, False], ["burger", MENU, None, 1, 24, False], ["burger", MENU, None, 1, 10, 0], ["burger", MENU, None, True, 10, False],
        ["burger", MENU, None, "near", 10, False], [5, MENU, None, 1, 10, False], ["burger", [], None, 1, 10, False], ["burger", {}, None, 1, 10, False],
        ["burger", {"burger": 0}, None, 1, 10, False], ["burger", {"burger": 1}, "PCT10", 1, 10, False], ["burger x99", {"burger": 100}, None, 1, 10, True],
        ["burger x99\nburger x99", {"burger": 100}, "OFF1", 1, 13, False], ["a\nb\nc", {"a": 5, "b": 5, "c": 5}, "BOGO:a", 0, 0, False],
        ["c\nb\na", {"a": 7, "b": 1, "c": 2}, None, 0, 23, True], [" 2   burger ", MENU, None, 2, 0, False], ["burger\t2", MENU, None, 2, 0, False]],
}


# v1.1 (after the first real run): hidden cases whose expected result the SPEC TEXT does not determine. In Python a bool is an int and the specs of
# these units say "int" without excluding bool; a non-str coupon is outside the stated contract. Every arm failed these units identically, which is
# the signature of a test defect, not of a model weakness. They are excluded (the specs of price_cart / delivery_fee / quote_order DO say that a
# bool never counts as an int, so their bool cases stay).
EXCLUDED_V1_1 = {
    "is_open": [[{"0": [[True, 20]]}, 0, 15]],
    "merge_slots": [[[[0, 10]], True]],
    "dedupe_events": [[[["a", True]], 3], [[["a", 1]], True]],
    "loyalty_points": [[[[100, 10]], True]],
    "schedule_slots": [[[["a", 3]], True, 1], [[["a", 3]], 5, True]],
    "price_cart": [[[["cola", 1]], PRICES, 5, 15]],
}


def hidden_inputs(fn, n_random=42, seed=20261101):
    """Edge cases first, then seeded random inputs. Duplicates are dropped; every expectation comes from the reference."""
    r = random.Random(f"{seed}:{fn}:hidden")
    seen, out = set(), []
    skip = {repr(a) for a in EXCLUDED_V1_1.get(fn, [])}
    for args in EDGE[fn] + [GEN[fn](r) for _ in range(n_random * 3)]:
        k = repr(args)
        if k in skip:
            continue
        if k in seen:
            continue
        seen.add(k)
        out.append(args)
        if len(out) >= len(EDGE[fn]) - len(skip) + n_random:
            break
    return out


def extra_inputs(fn, n=50, seed=777):
    """Inputs for the pyramid's differential voting (visible to it, so they must differ from the hidden suite's random part)."""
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
