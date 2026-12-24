# Task: six composite functions of the back-end of a WhatsApp restaurant bot

You are a senior Python engineer. A restaurant software company needs the six pure functions below for its WhatsApp ordering bot. Each of them combines several simpler rules (order lines, cart pricing, delivery fees, loyalty points, opening hours, slot scheduling, de-duplication) and adds new rules of its own; the rules of the simpler parts are written out in each specification. Implement all six in ONE Python file.

## Rules
- Python 3.11, standard library only. Allowed modules: re, math, itertools, functools, collections, bisect, string. Nothing else may be imported.
- Use exactly the function names and parameter names given. Every function is pure and deterministic: no input/output, no printing, no global mutable state, no randomness, no reading the clock. You may write private helper functions.
- Inputs and outputs are plain JSON-like values (str, int, float, bool, None, list, dict). Return lists (never tuples) wherever a list is described, and dicts with exactly the keys described.
- Money is always an integer number of minor units; never use floating point for money.
- Where a specification says ValueError, raise exactly ValueError (not a subclass, not another exception type).
- The specifications are complete: every behaviour that will be checked is determined by the text and the examples. Follow them literally, including the order in which checks are made.
- Your code will be run against a large hidden test-suite for each function (ordinary inputs, boundary values and invalid inputs). Correctness on that suite is the only thing that counts.
- The examples are authoritative. If your reading of the text ever disagrees with an example, the example wins.

## Answer format
Reply with exactly ONE fenced code block (```python ... ```) containing the complete file with all six functions, and nothing outside the block. No explanations, no test code, no usage examples. One attempt: you cannot ask questions.

## The six functions

### 1. `quote_v3`

```python
def quote_v3(text, menu, coupon, distance_km, hour, is_member, orders, today, redeem):
```

quote_v3(text, menu, coupon, distance_km, hour, is_member, orders, today, redeem) prices a WhatsApp order with loyalty redemption.
All money values are ints in minor units. Everywhere an int is expected a bool is NOT accepted. Argument errors raise ValueError (never another exception type); business problems are returned as described below. The rules of the functions this one is built from are given verbatim after the steps; the NEW RULES below are in addition to them and win wherever they overlap.

Argument errors (ValueError), checked before anything else: text is not a str; menu is not a dict; distance_km, hour or is_member invalid as in the delivery rules (but a distance over 10 km is NOT an argument error here: it is the problem out_of_range below); redeem is not a bool; orders or today invalid as in the loyalty rules (checked even when redeem is False).

Steps, in this exact order:
1. points = the first element of loyalty_points(orders, today) (the tier multiplier is included).
2. Remove every "\r" from text, split on "\n" and number the lines from 1. A line that is empty or only whitespace is skipped (it keeps its number). Every other line is parsed by the order-line rules. The first line that does not parse returns {"ok": False, "error": "bad_line", "line": n}; the first parsed name that is not a key of menu returns {"ok": False, "error": "unknown_item", "item": name}. When there is no non-blank line return {"ok": False, "error": "empty"}.
3. NEW RULE A (coupon digits): when coupon is a str, every Arabic-Indic digit in it is replaced by its ASCII digit (the digit rules of normalize_digits) before the cart rules see it. The cart is then priced by the cart rules with vat_percent 15. Any cart error (a bad coupon, a coupon that is neither a str nor None) returns {"ok": False, "error": "bad_coupon"}.
4. When distance_km > 10 return {"ok": False, "error": "out_of_range"}.
5. NEW RULE B (redemption): redeemed = min(points, 20% of the cart total after the coupon, rounded down) when redeem is True, else 0. total = cart total - redeemed. The "vat" of the result is the VAT contained in THIS reduced total (the cart VAT rule applied to total).
6. NEW RULE C (member delivery thresholds): delivery is the delivery fee of the delivery rules computed with subtotal = total (the reduced total, not the cart subtotal) and the given hour, EXCEPT that the free-delivery thresholds of a MEMBER are 8000 (12000 during surge hours); a non-member keeps 10000 (15000 during surge hours). Everything else of the delivery rules (base fee, surge, the member cap) is unchanged.
7. NEW RULE D (cash rounding): exact = total + delivery; total_due is exact rounded to the nearest multiple of 50, an exact half (a remainder of 25) rounding UP; rounding = total_due - exact (it can be negative). The "vat" is not recomputed.
Return {"ok": True, "items": ..., "subtotal": <cart subtotal before the coupon>, "discount": <coupon discount>, "redeemed": ..., "vat": ..., "delivery": ..., "rounding": ..., "total_due": ..., "points_left": points - redeemed} where items has one entry [name, qty, line_total] per distinct name, sorted by name, qty summed over its lines, line_total = menu price * qty (before any coupon).

Rules of the order line (verbatim):
Parsing one order line: first replace Arabic-Indic digits (U+0660..U+0669) and Extended Arabic-Indic digits (U+06F0..U+06F9) by the ASCII digits of the same value anywhere in the line. Split the line into tokens on whitespace (str.split()). A 'quantity token' is a token that is entirely one of: digits only ('3'), digits followed by one marker ('3x', '3X', '3×'), or one marker followed by digits ('x3', 'X3', '×3'); the markers are the characters x, X and ×. Examine the FIRST token: if it is a quantity token, its number is the quantity and the remaining tokens are the rest; otherwise examine the LAST token: if it is a quantity token, its number is the quantity and the tokens before it are the rest; otherwise the quantity is 1 and all tokens are the rest. When the quantity token that was used consisted of digits only, a rest token that is exactly one marker and sits right next to it (the first rest token when the quantity token was first, the last rest token when it was last) is dropped. The item name is the rest tokens joined with single spaces, converted to lower case. ValueError for: a line that is not a str; no tokens at all; an empty rest (nothing is left for the name); a quantity outside 1..99.

Rules of the cart (verbatim):
Cart pricing: money is an int number of minor units (e.g. halalas). lines is a list of [name, qty] pairs; prices maps an item name to its unit price (int >= 0) and every price already INCLUDES VAT; coupon is None or a string; vat_percent is an int >= 0. Raise ValueError if vat_percent is not an int >= 0, if a qty is not an int >= 1, if a name is not a key of prices, or if lines is empty (a bool never counts as an int). Lines with the same name are merged by adding their quantities before anything else. subtotal = sum(price * merged qty). Coupon (strip surrounding whitespace first; the keyword part is case-insensitive): 'PCT<n>' with n written as 1 to 3 digits and 1 <= n <= 100 gives discount = subtotal * n // 100 (rounded down); 'OFF<m>' (m digits) gives discount = min(m, subtotal); 'BOGO:<item>' (the text after the colon is the item name, compared case-sensitively and not stripped further; it must be a key of prices, otherwise ValueError) makes every second unit of that item free: discount = (merged qty of that item // 2) * its price, and 0 if the item is not in the cart. Any other coupon string, or n outside 1..100, raises ValueError. total = subtotal - discount. The VAT contained in total is total * vat_percent / (100 + vat_percent) rounded to the nearest integer, exact halves rounding UP. Result: a dict with the keys 'subtotal', 'discount', 'total', 'vat' and 'net', where net = total - vat.

Rules of delivery (verbatim; NEW RULE C changes its free-delivery thresholds for members):
Delivery fee: distance_km is an int or float >= 0 (not a bool, not NaN); subtotal is an int >= 0 in minor units; hour is an int 0..23; is_member is a bool; anything else raises ValueError (a bool is never accepted where an int is expected). Base fee by distance: up to and including 2 km -> 500; up to and including 5 km -> 800; up to and including 10 km -> 1500; more than 10 km -> ValueError. Surge hours are the hours 12, 13, 19, 20 and 21: during surge the fee is multiplied by 1.2 and then rounded UP to the next multiple of 50 (an exact multiple stays as it is). Members: the fee is then capped at 700. Free delivery: when subtotal is at least 10000, or at least 15000 during surge hours, the fee is 0. Apply the steps in this order: base, surge, member cap, free delivery. The result is an int.

Rules of loyalty_points (verbatim):
loyalty_points(orders, today) computes a customer's loyalty points. orders is a list of [day, amount] pairs where day is an int day number and amount an int >= 0 in minor units; today is an int day number (anything else is a ValueError). Only orders from the last 90 days count: those with 0 <= today - day <= 89 (orders in the future or older are ignored; they are still validated). Every counted order earns amount // 100 points, plus a bonus of 50 points when its amount is at least 20000. Let n be the number of counted orders. The tier is 'bronze' when n <= 3, 'silver' when n is 4 to 9, and 'gold' when n >= 10; the tier multiplies the sum of the points by 1, 1.5 and 2 respectively, rounded down to an int. Return [points, tier].

Rules of normalize_digits (verbatim):
normalize_digits(text) returns text with Arabic digits converted to ASCII. Every character in the Arabic-Indic range U+0660..U+0669 and in the Extended Arabic-Indic range U+06F0..U+06F9 is replaced by the ASCII digit of the same value. The Arabic decimal separator U+066B is replaced by '.', and the Arabic thousands separator U+066C is removed. Every other character is left exactly as it is (ASCII digits, spaces, Latin and Arabic letters, punctuation, newlines). ValueError if text is not a str.

Examples:
- quote_v3("2 burger\ncola x1", {"burger": 2500, "cola": 500, "fries": 800, "shawarma wrap": 1800, "7up": 450, "شاورما دجاج": 2200, "falafel": 1200}, null, 3.2, 15, false, [], 100, false)  ->  {"ok": true, "items": [["burger", 2, 5000], ["cola", 1, 500]], "subtotal": 5500, "discount": 0, "redeemed": 0, "vat": 717, "delivery": 800, "rounding": 0, "total_due": 6300, "points_left": 0}
- quote_v3("2 burger", {"burger": 2500, "cola": 500, "fries": 800, "shawarma wrap": 1800, "7up": 450, "شاورما دجاج": 2200, "falafel": 1200}, "PCT١٠", 1, 10, false, [], 100, false)  ->  {"ok": true, "items": [["burger", 2, 5000]], "subtotal": 5000, "discount": 500, "redeemed": 0, "vat": 587, "delivery": 500, "rounding": 0, "total_due": 5000, "points_left": 0}
- quote_v3("4 burger", {"burger": 2500, "cola": 500, "fries": 800, "shawarma wrap": 1800, "7up": 450, "شاورما دجاج": 2200, "falafel": 1200}, null, 1, 10, false, [[100, 25000], [99, 15000]], 100, true)  ->  {"ok": true, "items": [["burger", 4, 10000]], "subtotal": 10000, "discount": 0, "redeemed": 450, "vat": 1246, "delivery": 500, "rounding": 0, "total_due": 10050, "points_left": 0}
- quote_v3("3 burger\n2 fries", {"burger": 2500, "cola": 500, "fries": 800, "shawarma wrap": 1800, "7up": 450, "شاورما دجاج": 2200, "falafel": 1200}, null, 4, 10, true, [], 100, false)  ->  {"ok": true, "items": [["burger", 3, 7500], ["fries", 2, 1600]], "subtotal": 9100, "discount": 0, "redeemed": 0, "vat": 1187, "delivery": 0, "rounding": 0, "total_due": 9100, "points_left": 0}
- quote_v3("3 burger\n2 fries", {"burger": 2500, "cola": 500, "fries": 800, "shawarma wrap": 1800, "7up": 450, "شاورما دجاج": 2200, "falafel": 1200}, null, 4, 10, false, [], 100, false)  ->  {"ok": true, "items": [["burger", 3, 7500], ["fries", 2, 1600]], "subtotal": 9100, "discount": 0, "redeemed": 0, "vat": 1187, "delivery": 800, "rounding": 0, "total_due": 9900, "points_left": 0}
- quote_v3("3 burger\nfries", {"burger": 2500, "cola": 500, "fries": 800, "shawarma wrap": 1800, "7up": 450, "شاورما دجاج": 2200, "falafel": 1200}, null, 4, 10, true, [[100, 30000]], 100, true)  ->  {"ok": true, "items": [["burger", 3, 7500], ["fries", 1, 800]], "subtotal": 8300, "discount": 0, "redeemed": 350, "vat": 1037, "delivery": 700, "rounding": 0, "total_due": 8650, "points_left": 0}
- quote_v3("2 7up", {"burger": 2500, "cola": 500, "fries": 800, "shawarma wrap": 1800, "7up": 450, "شاورما دجاج": 2200, "falafel": 1200}, "OFF25", 1, 10, false, [], 100, false)  ->  {"ok": true, "items": [["7up", 2, 900]], "subtotal": 900, "discount": 25, "redeemed": 0, "vat": 114, "delivery": 500, "rounding": 25, "total_due": 1400, "points_left": 0}
- quote_v3("3 7up", {"burger": 2500, "cola": 500, "fries": 800, "shawarma wrap": 1800, "7up": 450, "شاورما دجاج": 2200, "falafel": 1200}, "PCT10", 1, 10, false, [], 100, false)  ->  {"ok": true, "items": [["7up", 3, 1350]], "subtotal": 1350, "discount": 135, "redeemed": 0, "vat": 158, "delivery": 500, "rounding": -15, "total_due": 1700, "points_left": 0}
- quote_v3("2 burger\n", {"burger": 2500, "cola": 500, "fries": 800, "shawarma wrap": 1800, "7up": 450, "شاورما دجاج": 2200, "falafel": 1200}, null, 11, 10, false, [], 100, false)  ->  {"ok": false, "error": "out_of_range"}

### 2. `intake_batch`

```python
def intake_batch(events, window, menu):
```

intake_batch(events, window, menu) prices a batch of incoming WhatsApp messages. events is a list of [id, t, text] (id a str, t an int, text a str); window is an int >= 0; menu is a dict.
All money values are ints in minor units. Everywhere an int is expected a bool is NOT accepted. Argument errors raise ValueError (never another exception type); business problems are returned as described below. The rules of the functions this one is built from are given verbatim after the steps; the NEW RULES below are in addition to them and win wherever they overlap.

Argument errors (ValueError), checked before anything else: events is not a list, window is not an int >= 0, menu is not a dict, or an event is not a list of exactly 3 items [str, int, str].

Steps, in this exact order:
1. NEW RULE A (ids): the key of an event is its id with Arabic-Indic digits replaced by ASCII digits (the digit rules of normalize_digits), then stripped of surrounding whitespace, then lower-cased. Duplicates are detected on the KEY: apply the rules of dedupe_events to the list of [key, t] of all events with the same window. "kept" is the list of indexes it keeps (ascending); every other index is "dropped" (ascending).
2. Each kept event is read, in kept order. Its text: remove every "\r", split on "\n", number the lines from 1; blank lines are skipped (they keep their number). For every other line: (a) NEW RULE B (coupon line): after replacing Arabic-Indic digits by ASCII digits and stripping, a line whose first 7 characters equal "coupon:" ignoring case is a coupon line; the rest of the line, stripped, is the coupon of the event (it may be empty); it is not an item. A second coupon line in the same event is a problem: status bad_line with that line number. (b) Otherwise the line is parsed by the order-line rules: a line that does not parse is a problem (bad_line, its line number); a parsed name that is not a key of menu is a problem (unknown_item, that item). The first problem found reading from the top ends the reading of this event (later lines are not looked at).
3. With no problem and no item line the status is empty. With no problem and items, the items are priced by the cart rules with vat_percent 15 and the coupon found (None when there is no coupon line): a cart error gives the status bad_coupon (an empty coupon text is a bad coupon); otherwise the status is ok.
4. The result of an event is {"index": i, "id": <the id exactly as received>, "status": ...} plus "line" (bad_line), "item" (unknown_item) or, for ok, "total" and "vat" of the cart. results lists the kept events in kept order; grand_total is the sum of "total" over the events with status ok and ok_count their number.
Return {"results": ..., "dropped": ..., "grand_total": ..., "ok_count": ...}.

Rules of the order line (verbatim):
Parsing one order line: first replace Arabic-Indic digits (U+0660..U+0669) and Extended Arabic-Indic digits (U+06F0..U+06F9) by the ASCII digits of the same value anywhere in the line. Split the line into tokens on whitespace (str.split()). A 'quantity token' is a token that is entirely one of: digits only ('3'), digits followed by one marker ('3x', '3X', '3×'), or one marker followed by digits ('x3', 'X3', '×3'); the markers are the characters x, X and ×. Examine the FIRST token: if it is a quantity token, its number is the quantity and the remaining tokens are the rest; otherwise examine the LAST token: if it is a quantity token, its number is the quantity and the tokens before it are the rest; otherwise the quantity is 1 and all tokens are the rest. When the quantity token that was used consisted of digits only, a rest token that is exactly one marker and sits right next to it (the first rest token when the quantity token was first, the last rest token when it was last) is dropped. The item name is the rest tokens joined with single spaces, converted to lower case. ValueError for: a line that is not a str; no tokens at all; an empty rest (nothing is left for the name); a quantity outside 1..99.

Rules of the cart (verbatim):
Cart pricing: money is an int number of minor units (e.g. halalas). lines is a list of [name, qty] pairs; prices maps an item name to its unit price (int >= 0) and every price already INCLUDES VAT; coupon is None or a string; vat_percent is an int >= 0. Raise ValueError if vat_percent is not an int >= 0, if a qty is not an int >= 1, if a name is not a key of prices, or if lines is empty (a bool never counts as an int). Lines with the same name are merged by adding their quantities before anything else. subtotal = sum(price * merged qty). Coupon (strip surrounding whitespace first; the keyword part is case-insensitive): 'PCT<n>' with n written as 1 to 3 digits and 1 <= n <= 100 gives discount = subtotal * n // 100 (rounded down); 'OFF<m>' (m digits) gives discount = min(m, subtotal); 'BOGO:<item>' (the text after the colon is the item name, compared case-sensitively and not stripped further; it must be a key of prices, otherwise ValueError) makes every second unit of that item free: discount = (merged qty of that item // 2) * its price, and 0 if the item is not in the cart. Any other coupon string, or n outside 1..100, raises ValueError. total = subtotal - discount. The VAT contained in total is total * vat_percent / (100 + vat_percent) rounded to the nearest integer, exact halves rounding UP. Result: a dict with the keys 'subtotal', 'discount', 'total', 'vat' and 'net', where net = total - vat.

Rules of dedupe_events (verbatim):
dedupe_events(events, window) removes duplicate webhook deliveries. events is a list of [id, t] pairs in the order they arrived, where id is a str and t an int number of seconds (arrival order is not necessarily time order); window is an int >= 0. Anything else is a ValueError. Process the events in arrival order, remembering for every id the t of the most recently KEPT event with that id. An event is a duplicate, and is dropped, when its id has been kept before and abs(t - remembered t) <= window; a dropped event does not change what is remembered. Every other event is kept and becomes the remembered t for its id. Return the list of indexes (positions in events) of the kept events, ascending.

Rules of normalize_digits (verbatim):
normalize_digits(text) returns text with Arabic digits converted to ASCII. Every character in the Arabic-Indic range U+0660..U+0669 and in the Extended Arabic-Indic range U+06F0..U+06F9 is replaced by the ASCII digit of the same value. The Arabic decimal separator U+066B is replaced by '.', and the Arabic thousands separator U+066C is removed. Every other character is left exactly as it is (ASCII digits, spaces, Latin and Arabic letters, punctuation, newlines). ValueError if text is not a str.

Examples:
- intake_batch([["ORD-1", 10, "2 burger"], ["ord-1 ", 12, "2 burger"], ["ORD-2", 14, "cola"]], 5, {"burger": 2500, "cola": 500, "fries": 800, "shawarma wrap": 1800, "7up": 450, "شاورما دجاج": 2200, "falafel": 1200})  ->  {"results": [{"index": 0, "id": "ORD-1", "status": "ok", "total": 5000, "vat": 652}, {"index": 2, "id": "ORD-2", "status": "ok", "total": 500, "vat": 65}], "dropped": [1], "grand_total": 5500, "ok_count": 2}
- intake_batch([["ORD-١", 10, "2 burger"], ["ord-1", 11, "cola"]], 5, {"burger": 2500, "cola": 500, "fries": 800, "shawarma wrap": 1800, "7up": 450, "شاورما دجاج": 2200, "falafel": 1200})  ->  {"results": [{"index": 0, "id": "ORD-١", "status": "ok", "total": 5000, "vat": 652}], "dropped": [1], "grand_total": 5000, "ok_count": 1}
- intake_batch([["a", 0, "2 burger\ncoupon: pct10"]], 0, {"burger": 2500, "cola": 500, "fries": 800, "shawarma wrap": 1800, "7up": 450, "شاورما دجاج": 2200, "falafel": 1200})  ->  {"results": [{"index": 0, "id": "a", "status": "ok", "total": 4500, "vat": 587}], "dropped": [], "grand_total": 4500, "ok_count": 1}
- intake_batch([["a", 0, "2 burger\nCoupon:PCT10\ncoupon: OFF100"]], 0, {"burger": 2500, "cola": 500, "fries": 800, "shawarma wrap": 1800, "7up": 450, "شاورما دجاج": 2200, "falafel": 1200})  ->  {"results": [{"index": 0, "id": "a", "status": "bad_line", "line": 3}], "dropped": [], "grand_total": 0, "ok_count": 0}
- intake_batch([["a", 0, "coupon: ٠٠"], ["b", 1, "cola\ncoupon:"]], 0, {"burger": 2500, "cola": 500, "fries": 800, "shawarma wrap": 1800, "7up": 450, "شاورما دجاج": 2200, "falafel": 1200})  ->  {"results": [{"index": 0, "id": "a", "status": "empty"}, {"index": 1, "id": "b", "status": "bad_coupon"}], "dropped": [], "grand_total": 0, "ok_count": 0}
- intake_batch([["a", 0, "2 burger\n  \nzzz\nfries"], ["b", 1, "burger x\n3 falafel"]], 0, {"burger": 2500, "cola": 500, "fries": 800, "shawarma wrap": 1800, "7up": 450, "شاورما دجاج": 2200, "falafel": 1200})  ->  {"results": [{"index": 0, "id": "a", "status": "unknown_item", "item": "zzz"}, {"index": 1, "id": "b", "status": "unknown_item", "item": "burger x"}], "dropped": [], "grand_total": 0, "ok_count": 0}
- intake_batch([["a", 0, "cola"], ["a", 9, "cola"], ["a", 18, "cola"]], 10, {"burger": 2500, "cola": 500, "fries": 800, "shawarma wrap": 1800, "7up": 450, "شاورما دجاج": 2200, "falafel": 1200})  ->  {"results": [{"index": 0, "id": "a", "status": "ok", "total": 500, "vat": 65}, {"index": 2, "id": "a", "status": "ok", "total": 500, "vat": 65}], "dropped": [1], "grand_total": 1000, "ok_count": 2}

### 3. `accept_order`

```python
def accept_order(hours, weekday, minute, distance_km, subtotal, is_member):
```

accept_order(hours, weekday, minute, distance_km, subtotal, is_member) decides when an order placed at (weekday, minute) is served and what its delivery costs.
All money values are ints in minor units. Everywhere an int is expected a bool is NOT accepted. Argument errors raise ValueError (never another exception type); business problems are returned as described below. The rules of the functions this one is built from are given verbatim after the steps; the NEW RULES below are in addition to them and win wherever they overlap.

Argument errors (ValueError), checked before anything else: hours, weekday or minute invalid as in the opening-hours rules; distance_km, subtotal or is_member invalid as in the delivery rules (a distance over 10 km is a ValueError, as there). The delivery rules also need an hour: it is not an argument here, it is the hour of the service moment (step 5), but the arguments above are validated at the start whatever that hour will be.

Steps, in this exact order:
1. open_now: whether the kitchen is open at (weekday, minute) (the opening-hours rules).
2. NEW RULE A (closing soon): when open_now, look at the 14 following minutes (minute+1 ... minute+14, rolling over to the next weekday after 1439 and from Sunday (6) to Monday (0)). When all of them are open, the status is "now" and the service moment is (weekday, minute). When any of them is closed, the status is "deferred_closing" and the service moment is the first open moment at or after the FIRST closed one of them (the rules of next_open).
3. When not open_now the status is "deferred_closed" and the service moment is next_open of (weekday, minute).
4. When the service moment does not exist (next_open gives None) return {"status": "unavailable", "service": None, "fee": None}.
5. NEW RULE B (service hour): fee is the delivery fee for (distance_km, subtotal, the hour of the SERVICE moment, is_member), the hour being its minute // 60.
6. NEW RULE C (deferred discount): when the status is not "now" and subtotal >= 5000, fee = max(0, fee - 200), applied after the free-delivery rule (a fee that is already 0 stays 0).
Return {"status": ..., "service": [weekday, minute], "fee": ...}.

Rules of the opening hours (verbatim):
Opening hours: hours is a dict whose keys are the strings '0'..'6' (0 = Monday ... 6 = Sunday) and whose values are lists of spans [open, close], both in minutes since midnight (open in 0..1439, close in 0..1440). A weekday that is missing or has an empty list has no spans of its own. A span with close > open covers the minutes open <= m < close of that same weekday. A span with close <= open crosses midnight: it covers the minutes m >= open of its own weekday AND the minutes m < close of the NEXT weekday (Sunday spills into Monday). So [1080, 120] is 18:00 to 02:00 the next day, [1080, 0] is 18:00 to midnight, and [600, 600] is a full 24 hours starting at 10:00. Spans may overlap; a moment is open when at least one span covers it. ValueError if hours is not a dict, has a key outside '0'..'6', or contains an invalid span anywhere (not a list of two ints with 0 <= open <= 1439 and 0 <= close <= 1440), even on a weekday that is not being asked about; ValueError if weekday is not an int in 0..6 or minute is not an int in 0..1439.

Rules of next_open (verbatim):
next_open(hours, weekday, minute) returns [weekday, minute] of the earliest moment at which the restaurant is open, starting with the given moment itself and then moving forward one minute at a time (minute 1439 is followed by minute 0 of the next weekday, and Sunday is followed by Monday), looking at most 7*24*60 - 1 minutes ahead of the given moment (that is, the candidates are the given moment plus 0 .. 10079 minutes). If the restaurant is open right now it returns the given weekday and minute. If no candidate is open it returns None. Opening hours: hours is a dict whose keys are the strings '0'..'6' (0 = Monday ... 6 = Sunday) and whose values are lists of spans [open, close], both in minutes since midnight (open in 0..1439, close in 0..1440). A weekday that is missing or has an empty list has no spans of its own. A span with close > open covers the minutes open <= m < close of that same weekday. A span with close <= open crosses midnight: it covers the minutes m >= open of its own weekday AND the minutes m < close of the NEXT weekday (Sunday spills into Monday). So [1080, 120] is 18:00 to 02:00 the next day, [1080, 0] is 18:00 to midnight, and [600, 600] is a full 24 hours starting at 10:00. Spans may overlap; a moment is open when at least one span covers it. ValueError if hours is not a dict, has a key outside '0'..'6', or contains an invalid span anywhere (not a list of two ints with 0 <= open <= 1439 and 0 <= close <= 1440), even on a weekday that is not being asked about; ValueError if weekday is not an int in 0..6 or minute is not an int in 0..1439.

Rules of delivery (verbatim):
Delivery fee: distance_km is an int or float >= 0 (not a bool, not NaN); subtotal is an int >= 0 in minor units; hour is an int 0..23; is_member is a bool; anything else raises ValueError (a bool is never accepted where an int is expected). Base fee by distance: up to and including 2 km -> 500; up to and including 5 km -> 800; up to and including 10 km -> 1500; more than 10 km -> ValueError. Surge hours are the hours 12, 13, 19, 20 and 21: during surge the fee is multiplied by 1.2 and then rounded UP to the next multiple of 50 (an exact multiple stays as it is). Members: the fee is then capped at 700. Free delivery: when subtotal is at least 10000, or at least 15000 during surge hours, the fee is 0. Apply the steps in this order: base, surge, member cap, free delivery. The result is an int.

Examples:
- accept_order({"4": [[1080, 120]], "5": [[600, 700]]}, 4, 1085, 3, 6000, false)  ->  {"status": "now", "service": [4, 1085], "fee": 800}
- accept_order({"4": [[1080, 120]], "5": [[600, 700]]}, 4, 1425, 3, 6000, false)  ->  {"status": "now", "service": [4, 1425], "fee": 800}
- accept_order({"4": [[1080, 120]], "5": [[600, 700]]}, 5, 110, 3, 6000, false)  ->  {"status": "deferred_closing", "service": [5, 600], "fee": 600}
- accept_order({"4": [[1080, 120]], "5": [[600, 700]]}, 5, 130, 3, 6000, false)  ->  {"status": "deferred_closed", "service": [5, 600], "fee": 600}
- accept_order({"5": [[720, 800]]}, 5, 710, 3, 3000, false)  ->  {"status": "deferred_closed", "service": [5, 720], "fee": 1000}
- accept_order({"0": [[600, 1380]], "1": [[600, 1380]], "2": [[600, 1380]], "3": [[600, 1380]], "4": [[780, 1440]], "5": [[780, 180]], "6": [[780, 1380]]}, 2, 1370, 2, 7000, false)  ->  {"status": "deferred_closing", "service": [3, 600], "fee": 300}
- accept_order({"4": [[1080, 120]], "5": [[600, 700]]}, 0, 0, 3, 9000, false)  ->  {"status": "deferred_closed", "service": [4, 1080], "fee": 600}
- accept_order({}, 2, 100, 3, 1000, false)  ->  {"status": "unavailable", "service": null, "fee": null}

### 4. `slot_plan`

```python
def slot_plan(orders, slot_minutes, capacity, min_gap, dup_window):
```

slot_plan(orders, slot_minutes, capacity, min_gap, dup_window) plans pickup slots for orders and reports when the counter is busy. orders is a list of [id, ready] (id a str, ready an int >= 0: minutes); slot_minutes and capacity are ints >= 1; min_gap and dup_window are ints >= 0.
All money values are ints in minor units. Everywhere an int is expected a bool is NOT accepted. Argument errors raise ValueError (never another exception type); business problems are returned as described below. The rules of the functions this one is built from are given verbatim after the steps; the NEW RULES below are in addition to them and win wherever they overlap.

Argument errors (ValueError), checked before anything else: orders is not a list, an order is not a list [str, int >= 0] of exactly 2 items, or any of the four ints is not an int in its range.

Steps, in this exact order:
1. NEW RULE A (duplicates): apply the rules of dedupe_events to the list of [id, ready] with window dup_window. kept is the list of indexes it keeps (ascending); dropped is every other index (ascending).
2. NEW RULE B (express lane): a kept order whose id starts with "x-" (lower-case x, case-sensitive) is an express order. The express orders are scheduled together by schedule_slots with capacity 1 (their own lane); all the other kept orders are scheduled together by schedule_slots with the given capacity (the normal lane). Each lane keeps the relative order of kept.
3. slots lists [id, slot_start] for every kept order in kept order, the slot start being the one its lane gave it.
4. NEW RULE C (busy windows): busy is merge_slots (with min_gap) applied to the spans [start, min(1440, start + slot_minutes)] of the slots whose start is below 1440; a slot that starts at 1440 or later is listed in slots but ignored in busy.
Return {"slots": ..., "busy": ..., "dropped": ...}.

Rules of dedupe_events (verbatim):
dedupe_events(events, window) removes duplicate webhook deliveries. events is a list of [id, t] pairs in the order they arrived, where id is a str and t an int number of seconds (arrival order is not necessarily time order); window is an int >= 0. Anything else is a ValueError. Process the events in arrival order, remembering for every id the t of the most recently KEPT event with that id. An event is a duplicate, and is dropped, when its id has been kept before and abs(t - remembered t) <= window; a dropped event does not change what is remembered. Every other event is kept and becomes the remembered t for its id. Return the list of indexes (positions in events) of the kept events, ascending.

Rules of schedule_slots (verbatim):
schedule_slots(orders, slot_minutes, capacity) assigns kitchen pickup slots. orders is a list of [id, ready] pairs (id a str, ready an int >= 0, the minute at which the order is ready); slot_minutes is an int >= 1 and capacity an int >= 1 (anything else is a ValueError). Slots start at multiples of slot_minutes. Handle the orders IN THE GIVEN ORDER; each order goes to the earliest slot whose start is >= its ready minute and that has fewer than capacity orders already assigned; a ready minute that is exactly a multiple of slot_minutes can use the slot starting at that minute. Return a list of [id, slot_start] pairs in the same order as orders.

Rules of merge_slots (verbatim):
merge_slots(slots, min_gap) merges booking slots. slots is a list of [start, end] pairs in minutes since midnight with 0 <= start < end <= 1440 (ints; otherwise ValueError); min_gap is an int >= 0 (otherwise ValueError); slots not a list is a ValueError. Sort the slots by (start, end). Walk through them in that order keeping a current merged slot: the next slot is merged into it when next.start - current.end <= min_gap (the difference is negative or zero when they overlap or touch), and then current.end becomes max(current.end, next.end); otherwise the current slot is finished and the next slot becomes the current one. Return the list of merged [start, end] lists in ascending order (an empty list for no slots).

Examples:
- slot_plan([["a", 0], ["a", 2], ["b", 3], ["c", 3]], 5, 1, 0, 3)  ->  {"slots": [["a", 0], ["b", 5], ["c", 10]], "busy": [[0, 15]], "dropped": [1]}
- slot_plan([["a", 0], ["x-1", 3], ["b", 3], ["c", 3]], 5, 1, 0, 0)  ->  {"slots": [["a", 0], ["x-1", 5], ["b", 5], ["c", 10]], "busy": [[0, 15]], "dropped": []}
- slot_plan([["x-1", 3], ["x-2", 3], ["x-3", 3]], 5, 3, 0, 0)  ->  {"slots": [["x-1", 5], ["x-2", 10], ["x-3", 15]], "busy": [[5, 20]], "dropped": []}
- slot_plan([["a", 0], ["b", 12]], 5, 2, 3, 0)  ->  {"slots": [["a", 0], ["b", 15]], "busy": [[0, 5], [15, 20]], "dropped": []}
- slot_plan([["a", 1435], ["b", 1436], ["c", 1437]], 10, 1, 0, 0)  ->  {"slots": [["a", 1440], ["b", 1450], ["c", 1460]], "busy": [], "dropped": []}
- slot_plan([], 5, 1, 0, 0)  ->  {"slots": [], "busy": [], "dropped": []}

### 5. `refund_quote`

```python
def refund_quote(lines, prices, coupon, distance_km, hour, is_member, returned, delivered):
```

refund_quote(lines, prices, coupon, distance_km, hour, is_member, returned, delivered) computes what to refund when part (or all) of a priced order is returned. lines, prices and coupon follow the cart rules (vat_percent is 15); distance_km, hour and is_member the delivery rules; returned is a list of [name, qty] (str, int >= 1); delivered is a bool.
All money values are ints in minor units. Everywhere an int is expected a bool is NOT accepted. Argument errors raise ValueError (never another exception type); business problems are returned as described below. The rules of the functions this one is built from are given verbatim after the steps; the NEW RULES below are in addition to them and win wherever they overlap.

Argument errors (ValueError), checked before anything else: delivered is not a bool; returned is not a list; the cart (lines, prices, coupon) is invalid by the cart rules (a bad coupon is an error HERE, not a returned problem); distance_km, hour or is_member invalid by the delivery rules (a distance over 10 km too); an entry of returned is not a list [str, int >= 1]; an entry returns more of a name than the lines hold (counting what the earlier entries of returned already took, and counting a name that appears on several lines once, summed).

Steps, in this exact order:
1. The ORIGINAL order is priced by the cart rules: orig_total and orig_vat. Its delivery fee fee0 is the delivery rules applied with subtotal = orig_total (and the given distance_km, hour, is_member).
2. The REMAINING lines are what is left after subtracting returned (a name with 0 left disappears). NEW RULE A: when something is left, it is priced AGAIN with the SAME coupon (the coupon is re-evaluated on the remaining cart: a BOGO of an item that is no longer there, for instance, gives no discount): rem_total and rem_vat; rem_fee is the delivery rules applied with subtotal = rem_total. When nothing is left, rem_total = rem_vat = rem_fee = 0.
3. goods_refund = orig_total - rem_total; vat_refund = orig_vat - rem_vat.
4. NEW RULE B (delivery): when delivered is True, delivery_refund = 0. Otherwise delivery_refund = fee0 - rem_fee. It is NEGATIVE when the remaining cart no longer reaches a free-delivery threshold: the customer then owes the difference.
5. NEW RULE C (points): points_clawback = P(orig_total) - P(rem_total), where P(x) is the first element of loyalty_points for ONE order of amount x counted on its own day (orders [[0, x]], today 0).
refund_total = goods_refund + delivery_refund.
Return {"goods_refund": ..., "vat_refund": ..., "delivery_refund": ..., "refund_total": ..., "points_clawback": ...}.

Rules of the cart (verbatim):
Cart pricing: money is an int number of minor units (e.g. halalas). lines is a list of [name, qty] pairs; prices maps an item name to its unit price (int >= 0) and every price already INCLUDES VAT; coupon is None or a string; vat_percent is an int >= 0. Raise ValueError if vat_percent is not an int >= 0, if a qty is not an int >= 1, if a name is not a key of prices, or if lines is empty (a bool never counts as an int). Lines with the same name are merged by adding their quantities before anything else. subtotal = sum(price * merged qty). Coupon (strip surrounding whitespace first; the keyword part is case-insensitive): 'PCT<n>' with n written as 1 to 3 digits and 1 <= n <= 100 gives discount = subtotal * n // 100 (rounded down); 'OFF<m>' (m digits) gives discount = min(m, subtotal); 'BOGO:<item>' (the text after the colon is the item name, compared case-sensitively and not stripped further; it must be a key of prices, otherwise ValueError) makes every second unit of that item free: discount = (merged qty of that item // 2) * its price, and 0 if the item is not in the cart. Any other coupon string, or n outside 1..100, raises ValueError. total = subtotal - discount. The VAT contained in total is total * vat_percent / (100 + vat_percent) rounded to the nearest integer, exact halves rounding UP. Result: a dict with the keys 'subtotal', 'discount', 'total', 'vat' and 'net', where net = total - vat.

Rules of delivery (verbatim):
Delivery fee: distance_km is an int or float >= 0 (not a bool, not NaN); subtotal is an int >= 0 in minor units; hour is an int 0..23; is_member is a bool; anything else raises ValueError (a bool is never accepted where an int is expected). Base fee by distance: up to and including 2 km -> 500; up to and including 5 km -> 800; up to and including 10 km -> 1500; more than 10 km -> ValueError. Surge hours are the hours 12, 13, 19, 20 and 21: during surge the fee is multiplied by 1.2 and then rounded UP to the next multiple of 50 (an exact multiple stays as it is). Members: the fee is then capped at 700. Free delivery: when subtotal is at least 10000, or at least 15000 during surge hours, the fee is 0. Apply the steps in this order: base, surge, member cap, free delivery. The result is an int.

Rules of loyalty_points (verbatim):
loyalty_points(orders, today) computes a customer's loyalty points. orders is a list of [day, amount] pairs where day is an int day number and amount an int >= 0 in minor units; today is an int day number (anything else is a ValueError). Only orders from the last 90 days count: those with 0 <= today - day <= 89 (orders in the future or older are ignored; they are still validated). Every counted order earns amount // 100 points, plus a bonus of 50 points when its amount is at least 20000. Let n be the number of counted orders. The tier is 'bronze' when n <= 3, 'silver' when n is 4 to 9, and 'gold' when n >= 10; the tier multiplies the sum of the points by 1, 1.5 and 2 respectively, rounded down to an int. Return [points, tier].

Examples:
- refund_quote([["burger", 3], ["cola", 2]], {"burger": 2500, "cola": 500, "fries": 800, "wrap": 1800, "salad": 1250}, "PCT10", 3, 15, false, [["burger", 2]], false)  ->  {"goods_refund": 4500, "vat_refund": 587, "delivery_refund": 0, "refund_total": 4500, "points_clawback": 45}
- refund_quote([["burger", 3], ["cola", 2]], {"burger": 2500, "cola": 500, "fries": 800, "wrap": 1800, "salad": 1250}, "BOGO:burger", 3, 15, false, [["burger", 3]], false)  ->  {"goods_refund": 5000, "vat_refund": 653, "delivery_refund": 0, "refund_total": 5000, "points_clawback": 50}
- refund_quote([["burger", 4]], {"burger": 2500, "cola": 500, "fries": 800, "wrap": 1800, "salad": 1250}, null, 3, 10, false, [["burger", 1]], false)  ->  {"goods_refund": 2500, "vat_refund": 326, "delivery_refund": -800, "refund_total": 1700, "points_clawback": 25}
- refund_quote([["burger", 4]], {"burger": 2500, "cola": 500, "fries": 800, "wrap": 1800, "salad": 1250}, null, 3, 10, true, [["burger", 1]], true)  ->  {"goods_refund": 2500, "vat_refund": 326, "delivery_refund": 0, "refund_total": 2500, "points_clawback": 25}
- refund_quote([["burger", 4]], {"burger": 2500, "cola": 500, "fries": 800, "wrap": 1800, "salad": 1250}, null, 3, 10, false, [["burger", 4]], false)  ->  {"goods_refund": 10000, "vat_refund": 1304, "delivery_refund": 0, "refund_total": 10000, "points_clawback": 100}
- refund_quote([["burger", 9]], {"burger": 2500, "cola": 500, "fries": 800, "wrap": 1800, "salad": 1250}, null, 3, 10, false, [["burger", 2]], true)  ->  {"goods_refund": 5000, "vat_refund": 652, "delivery_refund": 0, "refund_total": 5000, "points_clawback": 100}
- refund_quote([["burger", 1]], {"burger": 2500, "cola": 500, "fries": 800, "wrap": 1800, "salad": 1250}, null, 3, 10, false, [["burger", 2]], false)  ->  raises ValueError

### 6. `hours_report`

```python
def hours_report(hours, weekday, minute):
```

hours_report(hours, weekday, minute) normalizes opening hours and reports on the week. hours, weekday and minute follow the opening-hours rules (anything invalid is a ValueError, exactly as in is_open).
All money values are ints in minor units. Everywhere an int is expected a bool is NOT accepted. Argument errors raise ValueError (never another exception type); business problems are returned as described below. The rules of the functions this one is built from are given verbatim after the steps; the NEW RULES below are in addition to them and win wherever they overlap.

Steps, in this exact order:
1. NEW RULE A (normalization): every span [open, close] of a weekday d becomes plain intervals inside single days. When close > open: the interval [open, close] of day d. Otherwise (close <= open: the span crosses midnight): the interval [open, 1440] of day d and, when close > 0, the interval [0, close] of day (d + 1) mod 7. For each of the 7 days merge all its intervals (its own and those spilled over from the previous day) with merge_slots and min_gap 0, so overlapping or touching intervals become one. normalized is a dict from the day as a str ("0" .. "6") to its merged list of [start, end] sorted by start, only for the days that have at least one interval.
2. weekly_minutes = the total length of all the normalized intervals.
3. NEW RULE B (longest closed stretch): the week is a cycle of 7 * 1440 minutes (Sunday's last minute is followed by Monday's first). Intervals that touch across midnight (the end 1440 of a day and the start 0 of the next day, Sunday to Monday included) belong to one open run. longest_closed is the length of the longest stretch of consecutive closed minutes in the cycle: 10080 when nothing is open and 0 when everything is.
4. open_now and next_open are those of the opening-hours rules at (weekday, minute) (next_open is None when the kitchen never opens).
Return {"normalized": ..., "weekly_minutes": ..., "open_now": ..., "next_open": ..., "longest_closed": ...}.

Rules of the opening hours (verbatim):
Opening hours: hours is a dict whose keys are the strings '0'..'6' (0 = Monday ... 6 = Sunday) and whose values are lists of spans [open, close], both in minutes since midnight (open in 0..1439, close in 0..1440). A weekday that is missing or has an empty list has no spans of its own. A span with close > open covers the minutes open <= m < close of that same weekday. A span with close <= open crosses midnight: it covers the minutes m >= open of its own weekday AND the minutes m < close of the NEXT weekday (Sunday spills into Monday). So [1080, 120] is 18:00 to 02:00 the next day, [1080, 0] is 18:00 to midnight, and [600, 600] is a full 24 hours starting at 10:00. Spans may overlap; a moment is open when at least one span covers it. ValueError if hours is not a dict, has a key outside '0'..'6', or contains an invalid span anywhere (not a list of two ints with 0 <= open <= 1439 and 0 <= close <= 1440), even on a weekday that is not being asked about; ValueError if weekday is not an int in 0..6 or minute is not an int in 0..1439.

Rules of next_open (verbatim):
next_open(hours, weekday, minute) returns [weekday, minute] of the earliest moment at which the restaurant is open, starting with the given moment itself and then moving forward one minute at a time (minute 1439 is followed by minute 0 of the next weekday, and Sunday is followed by Monday), looking at most 7*24*60 - 1 minutes ahead of the given moment (that is, the candidates are the given moment plus 0 .. 10079 minutes). If the restaurant is open right now it returns the given weekday and minute. If no candidate is open it returns None. Opening hours: hours is a dict whose keys are the strings '0'..'6' (0 = Monday ... 6 = Sunday) and whose values are lists of spans [open, close], both in minutes since midnight (open in 0..1439, close in 0..1440). A weekday that is missing or has an empty list has no spans of its own. A span with close > open covers the minutes open <= m < close of that same weekday. A span with close <= open crosses midnight: it covers the minutes m >= open of its own weekday AND the minutes m < close of the NEXT weekday (Sunday spills into Monday). So [1080, 120] is 18:00 to 02:00 the next day, [1080, 0] is 18:00 to midnight, and [600, 600] is a full 24 hours starting at 10:00. Spans may overlap; a moment is open when at least one span covers it. ValueError if hours is not a dict, has a key outside '0'..'6', or contains an invalid span anywhere (not a list of two ints with 0 <= open <= 1439 and 0 <= close <= 1440), even on a weekday that is not being asked about; ValueError if weekday is not an int in 0..6 or minute is not an int in 0..1439.

Rules of merge_slots (verbatim):
merge_slots(slots, min_gap) merges booking slots. slots is a list of [start, end] pairs in minutes since midnight with 0 <= start < end <= 1440 (ints; otherwise ValueError); min_gap is an int >= 0 (otherwise ValueError); slots not a list is a ValueError. Sort the slots by (start, end). Walk through them in that order keeping a current merged slot: the next slot is merged into it when next.start - current.end <= min_gap (the difference is negative or zero when they overlap or touch), and then current.end becomes max(current.end, next.end); otherwise the current slot is finished and the next slot becomes the current one. Return the list of merged [start, end] lists in ascending order (an empty list for no slots).

Examples:
- hours_report({"4": [[1080, 120]], "5": [[600, 700]]}, 4, 1100)  ->  {"normalized": {"4": [[1080, 1440]], "5": [[0, 120], [600, 700]]}, "weekly_minutes": 580, "open_now": true, "next_open": [4, 1100], "longest_closed": 9020}
- hours_report({"0": [[600, 600]]}, 0, 599)  ->  {"normalized": {"0": [[600, 1440]], "1": [[0, 600]]}, "weekly_minutes": 1440, "open_now": false, "next_open": [0, 600], "longest_closed": 8640}
- hours_report({"0": [[600, 700], [650, 800], [800, 900]]}, 0, 0)  ->  {"normalized": {"0": [[600, 900]]}, "weekly_minutes": 300, "open_now": false, "next_open": [0, 600], "longest_closed": 9780}
- hours_report({"6": [[1200, 300]], "0": [[300, 400]]}, 6, 1300)  ->  {"normalized": {"0": [[0, 400]], "6": [[1200, 1440]]}, "weekly_minutes": 640, "open_now": true, "next_open": [6, 1300], "longest_closed": 9440}
- hours_report({}, 3, 100)  ->  {"normalized": {}, "weekly_minutes": 0, "open_now": false, "next_open": null, "longest_closed": 10080}
- hours_report({"0": [[0, 1440]], "1": [[0, 1440]], "2": [[0, 1440]], "3": [[0, 1440]], "4": [[0, 1440]], "5": [[0, 1440]], "6": [[0, 1440]]}, 3, 100)  ->  {"normalized": {"0": [[0, 1440]], "1": [[0, 1440]], "2": [[0, 1440]], "3": [[0, 1440]], "4": [[0, 1440]], "5": [[0, 1440]], "6": [[0, 1440]]}, "weekly_minutes": 10080, "open_now": true, "next_open": [3, 100], "longest_closed": 0}
- hours_report({"0": [[600, 1380]], "1": [[600, 1380]], "2": [[600, 1380]], "3": [[600, 1380]], "4": [[780, 1440]], "5": [[780, 180]], "6": [[780, 1380]]}, 1, 599)  ->  {"normalized": {"0": [[600, 1380]], "1": [[600, 1380]], "2": [[600, 1380]], "3": [[600, 1380]], "4": [[780, 1440]], "5": [[780, 1440]], "6": [[0, 180], [780, 1380]]}, "weekly_minutes": 5220, "open_now": false, "next_open": [1, 600], "longest_closed": 840}
