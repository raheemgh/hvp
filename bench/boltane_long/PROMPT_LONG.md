# Task: the complete back-end library of a WhatsApp restaurant bot

You are a senior Python engineer. A restaurant software company needs the 20 pure functions below for the back-end of its WhatsApp ordering bot (order parsing, pricing, opening hours, kitchen planning, loyalty, spreadsheets and workflow helpers). Implement ALL of them in ONE Python file. The functions are independent of each other: none calls another.

## Rules
- Python 3.11, standard library only. Allowed modules: re, math, itertools, functools, collections, bisect, string, datetime, heapq, fractions. Nothing else may be imported.
- Use exactly the function names and parameter names given. Every function is pure and deterministic: no input/output, no printing, no global mutable state, no randomness, no reading the clock.
- Inputs and outputs are plain JSON-like values (str, int, float, bool, None, list, dict). Return lists (never tuples) wherever a list is described, and dicts with exactly the keys described.
- Money is always an integer number of minor units (for example halalas or cents); never use floating point for money.
- Where a specification says ValueError, raise exactly ValueError (not a subclass, not another exception type).
- The specifications are complete: every behaviour that will be checked is determined by the text and the examples. Follow them literally, including the order in which checks are made.
- Your code will be run against a large hidden test-suite for each function (ordinary inputs, boundary values and invalid inputs). Correctness on that suite is the only thing that counts, function by function: one wrong function does not spoil the others, and a missing function counts as wrong.
- The examples are authoritative. If your reading of the text ever disagrees with an example, the example wins.

## Answer format
Reply with exactly ONE fenced code block (```python ... ```) containing the complete file with all 20 functions, and nothing outside the block. No explanations, no test code, no usage examples. One attempt: you cannot ask questions. The file is long: write all of it.

## The 20 functions

### 1. `normalize_digits`

```python
def normalize_digits(text):
```

normalize_digits(text) returns text with Arabic digits converted to ASCII. Every character in the Arabic-Indic range U+0660..U+0669 and in the Extended Arabic-Indic range U+06F0..U+06F9 is replaced by the ASCII digit of the same value. The Arabic decimal separator U+066B is replaced by '.', and the Arabic thousands separator U+066C is removed. Every other character is left exactly as it is (ASCII digits, spaces, Latin and Arabic letters, punctuation, newlines). ValueError if text is not a str.

Examples:
- normalize_digits("٣٥٫٥٠")  ->  "35.50"
- normalize_digits("Total: ١٬٢٠٠ SAR")  ->  "Total: 1200 SAR"
- normalize_digits("room ۱۲۳ / floor 4")  ->  "room 123 / floor 4"
- normalize_digits("abc")  ->  "abc"
- normalize_digits(5)  ->  raises ValueError

### 2. `parse_item_line`

```python
def parse_item_line(line):
```

parse_item_line(line) reads ONE line of a customer's WhatsApp order and returns [quantity, item_name] (a list with an int and a str). Parsing one order line: first replace Arabic-Indic digits (U+0660..U+0669) and Extended Arabic-Indic digits (U+06F0..U+06F9) by the ASCII digits of the same value anywhere in the line. Split the line into tokens on whitespace (str.split()). A 'quantity token' is a token that is entirely one of: digits only ('3'), digits followed by one marker ('3x', '3X', '3×'), or one marker followed by digits ('x3', 'X3', '×3'); the markers are the characters x, X and ×. Examine the FIRST token: if it is a quantity token, its number is the quantity and the remaining tokens are the rest; otherwise examine the LAST token: if it is a quantity token, its number is the quantity and the tokens before it are the rest; otherwise the quantity is 1 and all tokens are the rest. When the quantity token that was used consisted of digits only, a rest token that is exactly one marker and sits right next to it (the first rest token when the quantity token was first, the last rest token when it was last) is dropped. The item name is the rest tokens joined with single spaces, converted to lower case. ValueError for: a line that is not a str; no tokens at all; an empty rest (nothing is left for the name); a quantity outside 1..99.

Examples:
- parse_item_line("2 x burger")  ->  [2, "burger"]
- parse_item_line("Cola 3")  ->  [3, "cola"]
- parse_item_line("٣× شاورما دجاج")  ->  [3, "شاورما دجاج"]
- parse_item_line("7up")  ->  [1, "7up"]
- parse_item_line("fries x 0")  ->  raises ValueError

### 3. `price_cart`

```python
def price_cart(lines, prices, coupon, vat_percent):
```

price_cart(lines, prices, coupon, vat_percent) prices a customer's cart. Cart pricing: money is an int number of minor units (e.g. halalas). lines is a list of [name, qty] pairs; prices maps an item name to its unit price (int >= 0) and every price already INCLUDES VAT; coupon is None or a string; vat_percent is an int >= 0. Raise ValueError if vat_percent is not an int >= 0, if a qty is not an int >= 1, if a name is not a key of prices, or if lines is empty (a bool never counts as an int). Lines with the same name are merged by adding their quantities before anything else. subtotal = sum(price * merged qty). Coupon (strip surrounding whitespace first; the keyword part is case-insensitive): 'PCT<n>' with n written as 1 to 3 digits and 1 <= n <= 100 gives discount = subtotal * n // 100 (rounded down); 'OFF<m>' (m digits) gives discount = min(m, subtotal); 'BOGO:<item>' (the text after the colon is the item name, compared case-sensitively and not stripped further; it must be a key of prices, otherwise ValueError) makes every second unit of that item free: discount = (merged qty of that item // 2) * its price, and 0 if the item is not in the cart. Any other coupon string, or n outside 1..100, raises ValueError. total = subtotal - discount. The VAT contained in total is total * vat_percent / (100 + vat_percent) rounded to the nearest integer, exact halves rounding UP. Result: a dict with the keys 'subtotal', 'discount', 'total', 'vat' and 'net', where net = total - vat.

Examples:
- price_cart([["burger", 2], ["cola", 1]], {"burger": 2500, "cola": 500, "fries": 800, "wrap": 1800, "salad": 1250}, "PCT10", 15)  ->  {"subtotal": 5500, "discount": 550, "total": 4950, "vat": 646, "net": 4304}
- price_cart([["burger", 3]], {"burger": 2500, "cola": 500, "fries": 800, "wrap": 1800, "salad": 1250}, "BOGO:burger", 15)  ->  {"subtotal": 7500, "discount": 2500, "total": 5000, "vat": 652, "net": 4348}
- price_cart([["wrap", 1], ["wrap", 2]], {"burger": 2500, "cola": 500, "fries": 800, "wrap": 1800, "salad": 1250}, null, 0)  ->  {"subtotal": 5400, "discount": 0, "total": 5400, "vat": 0, "net": 5400}
- price_cart([["cola", 2]], {"burger": 2500, "cola": 500, "fries": 800, "wrap": 1800, "salad": 1250}, "OFF5000", 15)  ->  {"subtotal": 1000, "discount": 1000, "total": 0, "vat": 0, "net": 0}
- price_cart([["cola", 1]], {"burger": 2500, "cola": 500, "fries": 800, "wrap": 1800, "salad": 1250}, "SAVE5", 15)  ->  raises ValueError

### 4. `delivery_fee`

```python
def delivery_fee(distance_km, subtotal, hour, is_member):
```

delivery_fee(distance_km, subtotal, hour, is_member) returns the delivery fee for an order. Delivery fee: distance_km is an int or float >= 0 (not a bool, not NaN); subtotal is an int >= 0 in minor units; hour is an int 0..23; is_member is a bool; anything else raises ValueError (a bool is never accepted where an int is expected). Base fee by distance: up to and including 2 km -> 500; up to and including 5 km -> 800; up to and including 10 km -> 1500; more than 10 km -> ValueError. Surge hours are the hours 12, 13, 19, 20 and 21: during surge the fee is multiplied by 1.2 and then rounded UP to the next multiple of 50 (an exact multiple stays as it is). Members: the fee is then capped at 700. Free delivery: when subtotal is at least 10000, or at least 15000 during surge hours, the fee is 0. Apply the steps in this order: base, surge, member cap, free delivery. The result is an int.

Examples:
- delivery_fee(1.5, 3000, 15, false)  ->  500
- delivery_fee(4, 3000, 20, false)  ->  1000
- delivery_fee(4, 3000, 20, true)  ->  700
- delivery_fee(3, 12000, 20, false)  ->  1000
- delivery_fee(12, 100, 15, false)  ->  raises ValueError

### 5. `is_open`

```python
def is_open(hours, weekday, minute):
```

is_open(hours, weekday, minute) returns True when the restaurant is open at that weekday and minute, otherwise False. Opening hours: hours is a dict whose keys are the strings '0'..'6' (0 = Monday ... 6 = Sunday) and whose values are lists of spans [open, close], both in minutes since midnight (open in 0..1439, close in 0..1440). A weekday that is missing or has an empty list has no spans of its own. A span with close > open covers the minutes open <= m < close of that same weekday. A span with close <= open crosses midnight: it covers the minutes m >= open of its own weekday AND the minutes m < close of the NEXT weekday (Sunday spills into Monday). So [1080, 120] is 18:00 to 02:00 the next day, [1080, 0] is 18:00 to midnight, and [600, 600] is a full 24 hours starting at 10:00. Spans may overlap; a moment is open when at least one span covers it. ValueError if hours is not a dict, has a key outside '0'..'6', or contains an invalid span anywhere (not a list of two ints with 0 <= open <= 1439 and 0 <= close <= 1440), even on a weekday that is not being asked about; ValueError if weekday is not an int in 0..6 or minute is not an int in 0..1439.

Examples:
- is_open({"0": [[600, 1380]]}, 0, 600)  ->  true
- is_open({"0": [[600, 1380]]}, 0, 1380)  ->  false
- is_open({"4": [[1080, 120]]}, 5, 60)  ->  true
- is_open({"4": [[1080, 120]]}, 5, 120)  ->  false
- is_open({"6": [[600, 600]]}, 0, 599)  ->  true

### 6. `next_open`

```python
def next_open(hours, weekday, minute):
```

next_open(hours, weekday, minute) returns [weekday, minute] of the earliest moment at which the restaurant is open, starting with the given moment itself and then moving forward one minute at a time (minute 1439 is followed by minute 0 of the next weekday, and Sunday is followed by Monday), looking at most 7*24*60 - 1 minutes ahead of the given moment (that is, the candidates are the given moment plus 0 .. 10079 minutes). If the restaurant is open right now it returns the given weekday and minute. If no candidate is open it returns None. Opening hours: hours is a dict whose keys are the strings '0'..'6' (0 = Monday ... 6 = Sunday) and whose values are lists of spans [open, close], both in minutes since midnight (open in 0..1439, close in 0..1440). A weekday that is missing or has an empty list has no spans of its own. A span with close > open covers the minutes open <= m < close of that same weekday. A span with close <= open crosses midnight: it covers the minutes m >= open of its own weekday AND the minutes m < close of the NEXT weekday (Sunday spills into Monday). So [1080, 120] is 18:00 to 02:00 the next day, [1080, 0] is 18:00 to midnight, and [600, 600] is a full 24 hours starting at 10:00. Spans may overlap; a moment is open when at least one span covers it. ValueError if hours is not a dict, has a key outside '0'..'6', or contains an invalid span anywhere (not a list of two ints with 0 <= open <= 1439 and 0 <= close <= 1440), even on a weekday that is not being asked about; ValueError if weekday is not an int in 0..6 or minute is not an int in 0..1439.

Examples:
- next_open({"0": [[600, 1380]]}, 0, 1380)  ->  [0, 600]
- next_open({"4": [[1080, 120]]}, 4, 0)  ->  [4, 1080]
- next_open({}, 2, 100)  ->  null
- next_open({"1": [[600, 660]]}, 1, 661)  ->  [1, 600]

### 7. `merge_slots`

```python
def merge_slots(slots, min_gap):
```

merge_slots(slots, min_gap) merges booking slots. slots is a list of [start, end] pairs in minutes since midnight with 0 <= start < end <= 1440 (ints; otherwise ValueError); min_gap is an int >= 0 (otherwise ValueError); slots not a list is a ValueError. Sort the slots by (start, end). Walk through them in that order keeping a current merged slot: the next slot is merged into it when next.start - current.end <= min_gap (the difference is negative or zero when they overlap or touch), and then current.end becomes max(current.end, next.end); otherwise the current slot is finished and the next slot becomes the current one. Return the list of merged [start, end] lists in ascending order (an empty list for no slots).

Examples:
- merge_slots([[60, 120], [100, 180], [300, 360]], 0)  ->  [[60, 180], [300, 360]]
- merge_slots([[0, 60], [60, 90]], 0)  ->  [[0, 90]]
- merge_slots([[0, 60], [70, 90]], 10)  ->  [[0, 90]]
- merge_slots([[0, 60], [70, 90]], 9)  ->  [[0, 60], [70, 90]]
- merge_slots([], 5)  ->  []

### 8. `dedupe_events`

```python
def dedupe_events(events, window):
```

dedupe_events(events, window) removes duplicate webhook deliveries. events is a list of [id, t] pairs in the order they arrived, where id is a str and t an int number of seconds (arrival order is not necessarily time order); window is an int >= 0. Anything else is a ValueError. Process the events in arrival order, remembering for every id the t of the most recently KEPT event with that id. An event is a duplicate, and is dropped, when its id has been kept before and abs(t - remembered t) <= window; a dropped event does not change what is remembered. Every other event is kept and becomes the remembered t for its id. Return the list of indexes (positions in events) of the kept events, ascending.

Examples:
- dedupe_events([["a", 0], ["a", 5], ["b", 6], ["a", 12]], 6)  ->  [0, 2, 3]
- dedupe_events([["a", 0], ["a", 5], ["a", 10]], 6)  ->  [0, 2]
- dedupe_events([["x", 100], ["x", 90], ["x", 80]], 10)  ->  [0, 2]
- dedupe_events([["x", 1], ["x", 1]], 0)  ->  [0]

### 9. `loyalty_points`

```python
def loyalty_points(orders, today):
```

loyalty_points(orders, today) computes a customer's loyalty points. orders is a list of [day, amount] pairs where day is an int day number and amount an int >= 0 in minor units; today is an int day number (anything else is a ValueError). Only orders from the last 90 days count: those with 0 <= today - day <= 89 (orders in the future or older are ignored; they are still validated). Every counted order earns amount // 100 points, plus a bonus of 50 points when its amount is at least 20000. Let n be the number of counted orders. The tier is 'bronze' when n <= 3, 'silver' when n is 4 to 9, and 'gold' when n >= 10; the tier multiplies the sum of the points by 1, 1.5 and 2 respectively, rounded down to an int. Return [points, tier].

Examples:
- loyalty_points([[100, 5000], [50, 25000]], 100)  ->  [350, "bronze"]
- loyalty_points([], 10)  ->  [0, "bronze"]
- loyalty_points([[10, 1000], [11, 1000], [12, 1000], [13, 1000]], 20)  ->  [60, "silver"]
- loyalty_points([[0, 20000]], 90)  ->  [0, "bronze"]
- loyalty_points([[0, 20000]], 89)  ->  [250, "bronze"]

### 10. `schedule_slots`

```python
def schedule_slots(orders, slot_minutes, capacity):
```

schedule_slots(orders, slot_minutes, capacity) assigns kitchen pickup slots. orders is a list of [id, ready] pairs (id a str, ready an int >= 0, the minute at which the order is ready); slot_minutes is an int >= 1 and capacity an int >= 1 (anything else is a ValueError). Slots start at multiples of slot_minutes. Handle the orders IN THE GIVEN ORDER; each order goes to the earliest slot whose start is >= its ready minute and that has fewer than capacity orders already assigned; a ready minute that is exactly a multiple of slot_minutes can use the slot starting at that minute. Return a list of [id, slot_start] pairs in the same order as orders.

Examples:
- schedule_slots([["a", 0], ["b", 3], ["c", 3]], 5, 1)  ->  [["a", 0], ["b", 5], ["c", 10]]
- schedule_slots([["a", 10], ["b", 10], ["c", 10]], 10, 2)  ->  [["a", 10], ["b", 10], ["c", 20]]
- schedule_slots([["a", 7], ["b", 1]], 5, 2)  ->  [["a", 10], ["b", 5]]
- schedule_slots([["a", 1]], 0, 1)  ->  raises ValueError

### 11. `quote_order`

```python
def quote_order(text, menu, coupon, distance_km, hour, is_member):
```

quote_order(text, menu, coupon, distance_km, hour, is_member) turns a customer's WhatsApp message into a price quote for a restaurant. Money is an int number of minor units. menu maps a lower-case item name to its unit price (an int >= 0, VAT included). The VAT rate is fixed at 15 percent. Argument errors: raise ValueError if text is not a str, menu is not a dict, or distance_km, hour or is_member are invalid as described in the delivery rules below (a negative or NaN distance, an hour outside 0..23, is_member not a bool, a bool where a number is expected). Otherwise the function NEVER raises: problems with the order are returned as a dict with 'ok': False. Steps, in this exact order. (1) Split text into lines on '\n' after deleting every '\r'; lines are numbered from 1; blank lines (only whitespace) are skipped but still count in the numbering. (2) Go through the non-blank lines from top to bottom: parse the line with the line rules below; if that raises, return {'ok': False, 'error': 'bad_line', 'line': <its number>}; then look the item name up in menu and if it is missing return {'ok': False, 'error': 'unknown_item', 'item': <the name>}. The first problem found ends the function. (3) If there was no non-blank line return {'ok': False, 'error': 'empty'}. (4) Price the cart with the cart rules below, using the parsed [name, qty] pairs, menu as prices, coupon and vat_percent 15; if the cart rules raise ValueError (an invalid coupon, or a BOGO item that is not on the menu) return {'ok': False, 'error': 'bad_coupon'}. (5) If distance_km is greater than 10 return {'ok': False, 'error': 'out_of_range'}. (6) The delivery fee comes from the delivery rules, using distance_km, the cart TOTAL after discount (VAT included) as the subtotal, hour and is_member; delivery gets no coupon discount and carries no VAT. On success return {'ok': True, 'items': [[name, qty, line_total], ...], 'subtotal': ..., 'discount': ..., 'vat': ..., 'delivery': <fee>, 'total_due': <total after discount + fee>} where items has one entry per distinct item name with the quantities merged, sorted by name in ascending code point order, line_total = menu[name] * qty; subtotal, discount and vat come from the cart rules (vat is the VAT contained in the total after discount; delivery is not part of it). Parsing one order line: first replace Arabic-Indic digits (U+0660..U+0669) and Extended Arabic-Indic digits (U+06F0..U+06F9) by the ASCII digits of the same value anywhere in the line. Split the line into tokens on whitespace (str.split()). A 'quantity token' is a token that is entirely one of: digits only ('3'), digits followed by one marker ('3x', '3X', '3×'), or one marker followed by digits ('x3', 'X3', '×3'); the markers are the characters x, X and ×. Examine the FIRST token: if it is a quantity token, its number is the quantity and the remaining tokens are the rest; otherwise examine the LAST token: if it is a quantity token, its number is the quantity and the tokens before it are the rest; otherwise the quantity is 1 and all tokens are the rest. When the quantity token that was used consisted of digits only, a rest token that is exactly one marker and sits right next to it (the first rest token when the quantity token was first, the last rest token when it was last) is dropped. The item name is the rest tokens joined with single spaces, converted to lower case. ValueError for: a line that is not a str; no tokens at all; an empty rest (nothing is left for the name); a quantity outside 1..99. Cart pricing: money is an int number of minor units (e.g. halalas). lines is a list of [name, qty] pairs; prices maps an item name to its unit price (int >= 0) and every price already INCLUDES VAT; coupon is None or a string; vat_percent is an int >= 0. Raise ValueError if vat_percent is not an int >= 0, if a qty is not an int >= 1, if a name is not a key of prices, or if lines is empty (a bool never counts as an int). Lines with the same name are merged by adding their quantities before anything else. subtotal = sum(price * merged qty). Coupon (strip surrounding whitespace first; the keyword part is case-insensitive): 'PCT<n>' with n written as 1 to 3 digits and 1 <= n <= 100 gives discount = subtotal * n // 100 (rounded down); 'OFF<m>' (m digits) gives discount = min(m, subtotal); 'BOGO:<item>' (the text after the colon is the item name, compared case-sensitively and not stripped further; it must be a key of prices, otherwise ValueError) makes every second unit of that item free: discount = (merged qty of that item // 2) * its price, and 0 if the item is not in the cart. Any other coupon string, or n outside 1..100, raises ValueError. total = subtotal - discount. The VAT contained in total is total * vat_percent / (100 + vat_percent) rounded to the nearest integer, exact halves rounding UP. Result: a dict with the keys 'subtotal', 'discount', 'total', 'vat' and 'net', where net = total - vat. Delivery fee: distance_km is an int or float >= 0 (not a bool, not NaN); subtotal is an int >= 0 in minor units; hour is an int 0..23; is_member is a bool; anything else raises ValueError (a bool is never accepted where an int is expected). Base fee by distance: up to and including 2 km -> 500; up to and including 5 km -> 800; up to and including 10 km -> 1500; more than 10 km -> ValueError. Surge hours are the hours 12, 13, 19, 20 and 21: during surge the fee is multiplied by 1.2 and then rounded UP to the next multiple of 50 (an exact multiple stays as it is). Members: the fee is then capped at 700. Free delivery: when subtotal is at least 10000, or at least 15000 during surge hours, the fee is 0. Apply the steps in this order: base, surge, member cap, free delivery. The result is an int.

Examples:
- quote_order("2 burger\ncola x1", {"burger": 2500, "cola": 500, "fries": 800, "shawarma wrap": 1800, "7up": 450, "شاورما دجاج": 2200, "falafel": 1200}, null, 3.2, 15, false)  ->  {"ok": true, "items": [["burger", 2, 5000], ["cola", 1, 500]], "subtotal": 5500, "discount": 0, "vat": 717, "delivery": 800, "total_due": 6300}
- quote_order("burger\n\n  zzz\nfries", {"burger": 2500, "cola": 500, "fries": 800, "shawarma wrap": 1800, "7up": 450, "شاورما دجاج": 2200, "falafel": 1200}, null, 3, 15, false)  ->  {"ok": false, "error": "unknown_item", "item": "zzz"}
- quote_order("٢ شاورما دجاج", {"burger": 2500, "cola": 500, "fries": 800, "shawarma wrap": 1800, "7up": 450, "شاورما دجاج": 2200, "falafel": 1200}, "PCT10", 1, 10, true)  ->  {"ok": true, "items": [["شاورما دجاج", 2, 4400]], "subtotal": 4400, "discount": 440, "vat": 517, "delivery": 500, "total_due": 4460}
- quote_order("", {"burger": 2500, "cola": 500, "fries": 800, "shawarma wrap": 1800, "7up": 450, "شاورما دجاج": 2200, "falafel": 1200}, null, 1, 10, false)  ->  {"ok": false, "error": "empty"}
- quote_order("3 falafel", {"burger": 2500, "cola": 500, "fries": 800, "shawarma wrap": 1800, "7up": 450, "شاورما دجاج": 2200, "falafel": 1200}, "BOGO:falafel", 12, 10, false)  ->  {"ok": false, "error": "out_of_range"}

### 12. `cron_next`

```python
def cron_next(expr, after):
```

cron_next(expr, after) returns the first minute strictly AFTER the minute `after` at which the cron expression `expr` fires, as a list [year, month, day, hour, minute], or None if it does not fire again up to and including 2099-12-31 23:59. `after` is a list of five ints (a bool is never an int) [year, month, day, hour, minute] naming a real Gregorian date and time: year 1970..2099, month 1..12, the day must exist in that month (leap years: divisible by 4, except centuries not divisible by 400), hour 0..23, minute 0..59. There is no time zone and no daylight saving: every day has 24 hours, and the answer is always a minute later than `after` (never equal to it). The function must answer in well under a second for every input, including expressions that never fire (for example February 30th).
expr is a str that is split on whitespace (str.split()) into exactly FIVE fields: minute (range 0..59), hour (0..23), day-of-month (1..31), month (1..12) and day-of-week (0..7, where 0 and 7 both mean Sunday, 1 = Monday ... 6 = Saturday). A field is a comma-separated list of items; an empty item (as in '1,,2' or a trailing comma) is invalid. An item is one of: '*' (every value of the field's range); '*/s' (every s-th value of the range, starting at the range's first value: 1 for day-of-month and month, 0 for the others, so month '*/5' is 1, 6, 11 and day-of-month '*/10' is 1, 11, 21, 31); 'a' (the single value a); 'a-b' (every value from a to b, a <= b); 'a-b/s' (every s-th value from a to b, starting at a). Numbers are ASCII digits only (no sign, no spaces, no other characters); s is an int >= 1 without an upper limit (a step larger than the range selects only the first value); a and b must lie inside the field's range, and for day-of-week the value 7 is allowed as a value and as the end of a range ('5-7' is Friday, Saturday and Sunday; '0-7' is every day; '*/2' is 0, 2, 4, 6). Every other form ('a/s', '*-5', 'MON', '?', '@daily', '1-2-3', '1/2/3') is invalid. After parsing, day-of-week 7 is the same as 0.
A day fires when its month is selected and: if BOTH the day-of-month field text and the day-of-week field text differ from the single character '*' (so '*/2' counts as restricted), the day matches when its day-of-month is selected OR its weekday is selected; otherwise (at least one of the two fields is exactly '*') it matches when its day-of-month is selected AND its weekday is selected. On a matching day every combination of a selected hour and a selected minute fires. ValueError for: expr not a str; a number of fields other than five; any invalid item or value; `after` not a list of five ints or not a real date and time within the limits.

Examples:
- cron_next("*/15 9-17 * * 1-5", [2026, 11, 6, 17, 50])  ->  [2026, 11, 9, 9, 0]
- cron_next("0 0 13 * 5", [2026, 11, 6, 0, 0])  ->  [2026, 11, 13, 0, 0]
- cron_next("0 0 1 * 1", [2026, 11, 1, 0, 0])  ->  [2026, 11, 2, 0, 0]
- cron_next("30 4 29 2 *", [2096, 2, 29, 4, 30])  ->  null
- cron_next("0 0 */10 */5 7", [2026, 1, 1, 0, 0])  ->  [2026, 1, 4, 0, 0]
- cron_next("0 0 30 2 *", [2026, 1, 1, 0, 0])  ->  null
- cron_next("61 * * * *", [2026, 1, 1, 0, 0])  ->  raises ValueError

### 13. `kitchen_plan`

```python
def kitchen_plan(orders, stations):
```

kitchen_plan(orders, stations) simulates a restaurant kitchen and returns, for every order in the input order, [order_id, finish, late]. stations is a non-empty dict mapping a station name (str) to [capacity, close]: capacity is an int >= 1 (the number of identical slots; a running item occupies exactly one slot of its station) and close is None or an int >= 0 (no item may START at that station at a time t >= close; an item that has started always finishes). orders is a non-empty list of [order_id, placed, due, items]: order_id is a str (all ids different), placed and due are ints >= 0 (minutes), items is a non-empty list of [station, duration] with station a key of stations and duration an int >= 1. The items of one order are made strictly one after another in the listed order: item k+1 may start only when item k has finished; item 0 may start at time `placed` or later. ValueError for any violation of the above (a bool never counts as an int; the [capacity, close] lists and the [station, duration] lists must have exactly two entries).
Simulation (all times are integers). The clock starts at the smallest `placed`. At each instant t do, in this order: (1) every running item whose end time is <= t finishes: it frees its slot and the next item of its order becomes ready from that end time on (when it was the last item, the order's finish is that end time). (2) For each station (stations are independent of each other) repeat: the READY items of the station are the next unstarted item of every order that has no running item, is not dropped, has placed <= t, has been ready since a time <= t, and whose station is this one; if there are none, stop for this station; if the station's close is not None and t >= close, every order that is ready for this station is DROPPED (it never starts or finishes another item; its finish stays None) and you stop for this station; if the station has no free slot, stop; otherwise start the ready item with the smallest key, in the lowest-numbered free slot of the station: it ends at t + duration, then repeat. The key of a ready item is (0 if its order is a RUSH order else 1, due, position of the order in the input list), where an order is RUSH when due - placed <= 10 (this difference may be negative). (3) The next instant is the smallest of: the end times of the running items (all are > t), and the ready times of non-dropped orders that have no running item, still have an unstarted item and are not ready yet (> t); when there is no such time the simulation ends.
Result, per order in input order: [order_id, finish, late] where finish is the end time of its last item (None when the order was dropped) and late is max(0, finish - due) (None when finish is None).

Examples:
- kitchen_plan([["a", 0, 20, [["grill", 10], ["fry", 5]]], ["b", 0, 12, [["grill", 10]]]], {"grill": [1, null], "fry": [1, null]})  ->  [["a", 25, 5], ["b", 10, 0]]
- kitchen_plan([["x", 0, 5, [["grill", 4]]], ["y", 0, 30, [["grill", 4]]], ["z", 0, 8, [["grill", 4]]]], {"grill": [1, null]})  ->  [["x", 4, 0], ["y", 12, 0], ["z", 8, 0]]
- kitchen_plan([["late", 5, 50, [["bar", 3]]], ["ok", 0, 40, [["bar", 3]]]], {"bar": [1, 5]})  ->  [["late", null, null], ["ok", 3, 0]]

### 14. `loyalty_ledger`

```python
def loyalty_ledger(events, rules, at_day):
```

loyalty_ledger(events, rules, at_day) returns the state of one customer's loyalty points on day `at_day`. rules is a dict with exactly the keys 'expiry_days' (int >= 1), 'window_days' (int >= 1) and 'tiers': a non-empty list of [threshold, name, multiplier] with threshold an int >= 0, strictly increasing from one entry to the next and the first threshold exactly 0, name a non-empty str and multiplier an int >= 100 (a percentage). events is a list (possibly empty) of [day, kind, amount]: day an int >= 0 with the days never decreasing along the list, kind 'earn' or 'redeem', amount an int >= 1; at_day is an int that is not smaller than the last event day. ValueError for any violation (a bool never counts as an int).
Process the events in list order. TIER at day d: Q is the sum of the BASE amounts (the 'amount' fields, not the multiplied points) of the 'earn' events already processed (earlier in the list) whose day lies in [d - window_days + 1, d]; the tier is the entry with the highest threshold that is <= Q. An 'earn' event at day d with base amount a creates a LOT [d, points] with points = a * multiplier // 100, where the multiplier is that of the tier at day d computed BEFORE this event is added (a lot with 0 points is not created). A lot earned on day e is valid on the days e .. e + expiry_days - 1 and expired from day e + expiry_days on. A 'redeem' event at day d with amount a first looks at the VALID lots (valid on day d, points left > 0): if their remaining points add up to less than a, the event is REJECTED (its index in the list is recorded and nothing changes); otherwise a points are taken from the valid lots oldest first (earlier earn day first; lots of the same day in the order they were created), each lot giving all it has before the next one is used.
Result: a dict with 'balance' (the points left in lots valid on day at_day), 'expired' (the points left in lots expired on day at_day, however long ago they expired), 'tier' (the tier NAME at day at_day, computed as above from all earn events), 'rejected' (the list of rejected event indexes, increasing) and 'lots' (the list of [earn_day, points_left] of the lots valid on day at_day with points left > 0, oldest first).

Examples:
- loyalty_ledger([[0, "earn", 100], [5, "earn", 1000], [6, "redeem", 50], [40, "redeem", 5000]], {"expiry_days": 30, "window_days": 30, "tiers": [[0, "base", 100], [500, "silver", 110], [2000, "gold", 125]]}, 45)  ->  {"balance": 0, "expired": 1050, "tier": "base", "rejected": [3], "lots": []}
- loyalty_ledger([[0, "earn", 600], [1, "earn", 100], [2, "redeem", 20]], {"expiry_days": 30, "window_days": 30, "tiers": [[0, "base", 100], [500, "silver", 110], [2000, "gold", 125]]}, 3)  ->  {"balance": 690, "expired": 0, "tier": "silver", "rejected": [], "lots": [[0, 580], [1, 110]]}
- loyalty_ledger([[0, "earn", 100], [29, "redeem", 100], [30, "earn", 10]], {"expiry_days": 30, "window_days": 30, "tiers": [[0, "base", 100], [500, "silver", 110], [2000, "gold", 125]]}, 30)  ->  {"balance": 10, "expired": 0, "tier": "base", "rejected": [], "lots": [[30, 10]]}

### 15. `inventory_alloc`

```python
def inventory_alloc(stock, subs, orders):
```

inventory_alloc(stock, subs, orders) allocates scarce stock to orders and returns {'orders': [...], 'stock': {...}}. stock is a non-empty dict sku (str) -> int >= 0. subs is a dict sku -> list of substitute skus: the key and every substitute must be keys of stock, a substitute is never its own key, and a list has no duplicates (substitution is one level only: the substitutes of a substitute are never used). orders is a list (possibly empty) of [order_id, priority, lines, allow_partial]: order_id a str (all different), priority an int (any sign; higher = more urgent), lines a non-empty list of [sku, qty] (sku a key of stock, qty an int >= 1; the same sku may appear several times) and allow_partial a bool. ValueError for any violation (a bool is never an int).
Orders are served one at a time in the order of decreasing priority; equal priorities keep the input order. To serve an order work on a copy of the current stock and go through its lines in order: for a line [sku, qty] take as much as possible from sku (up to qty), then, while units are still missing, from each substitute of sku in the listed order (one unit of a substitute replaces one unit of sku); every unit taken reduces the working stock at once, so later lines see it. The allocation of the order lists, per sku, the total taken, in the order in which each sku was first taken. An order is SHORT when at least one of its lines could not be completed. A SHORT order is 'rejected' (nothing is taken from the real stock, allocation []) when allow_partial is false or when nothing at all could be taken; otherwise it is 'partial'. An order that is not short is 'filled'. Filled and partial orders keep their allocation: the real stock becomes the working stock.
Result: 'orders' is the list [order_id, status, allocation] in the INPUT order, where status is 'filled', 'partial' or 'rejected' and allocation is a list of [sku, quantity]; 'stock' is the final stock dict with the same keys in the same order as the input.

Examples:
- inventory_alloc({"a": 3, "b": 2, "c": 5}, {"a": ["b"]}, [["o1", 1, [["a", 4]], false], ["o2", 5, [["a", 2], ["c", 1]], true]])  ->  {"orders": [["o1", "rejected", []], ["o2", "filled", [["a", 2], ["c", 1]]]], "stock": {"a": 1, "b": 2, "c": 4}}
- inventory_alloc({"a": 1, "b": 1}, {"a": ["b"]}, [["p", 0, [["a", 2], ["a", 1]], true], ["q", 0, [["b", 1]], false]])  ->  {"orders": [["p", "partial", [["a", 1], ["b", 1]]], ["q", "rejected", []]], "stock": {"a": 0, "b": 0}}
- inventory_alloc({"a": 0, "b": 4}, {"a": ["b"], "b": ["a"]}, [["only", 2, [["a", 3]], true]])  ->  {"orders": [["only", "filled", [["b", 3]]]], "stock": {"a": 0, "b": 1}}

### 16. `a1_range`

```python
def a1_range(ref, max_rows, max_cols):
```

a1_range(ref, max_rows, max_cols) parses a spreadsheet range written in A1 notation and returns [sheet, first_row, first_col, last_row, last_col]: 1-based, inclusive, sheet a str or None. max_rows and max_cols are ints >= 1 (the size of the sheet; a bool never counts as an int). Syntax of ref: an optional sheet prefix followed by the range. The sheet prefix is either an UNQUOTED name made only of ASCII letters, digits and underscore that does not start with a digit, followed by '!'; or a QUOTED name: a single quote, the name (any characters; a single quote inside the name is written as two single quotes; the name must not be empty), a single quote and '!'. The range is one or two endpoints separated by ONE colon; no space is allowed anywhere outside a quoted name. An endpoint is a CELL (column letters then row digits, like 'B7'), a COLUMN (letters only, like 'B') or a ROW (digits only, like '7'). Column letters are 1 to 3 ASCII letters, upper or lower case ('b' = 'B'), A = 1, ..., Z = 26, AA = 27, ..., ZZZ = 18278; row digits are an ASCII number without leading zeros (so 0, 00 and 07 are invalid). A '$' may stand directly before the column letters and/or directly before the row digits of an endpoint ('$B$7', '$B', '$7', 'B$7') and changes nothing. Allowed shapes: a single CELL ('B7' gives that one cell); CELL:CELL (any two corners; the result is normalised so that first <= last in both directions); COLUMN:COLUMN (whole columns: rows 1..max_rows, columns in increasing order); ROW:ROW (whole rows: columns 1..max_cols, rows in increasing order); CELL:COLUMN ('B7:D' = from row 7 down to max_rows, columns B..D in either order). Every other shape is invalid (a lone COLUMN or ROW, COLUMN:CELL, ROW:CELL, CELL:ROW, COLUMN:ROW, ROW:COLUMN, three endpoints, an empty part). Every column and every row that is used must be within max_cols and max_rows. ValueError for anything invalid (also when ref is not a str).

Examples:
- a1_range("'My ''Sheet'!$A$2:C", 100, 26)  ->  ["My 'Sheet", 2, 1, 100, 3]
- a1_range("B:b", 10, 26)  ->  [null, 1, 2, 10, 2]
- a1_range("3:2", 10, 26)  ->  [null, 2, 1, 3, 26]
- a1_range("Z9:A1", 10, 26)  ->  [null, 1, 1, 9, 26]
- a1_range("Sheet1!A1", 10, 26)  ->  ["Sheet1", 1, 1, 1, 1]
- a1_range("A:C5", 10, 26)  ->  raises ValueError
- a1_range("A01", 10, 26)  ->  raises ValueError

### 17. `quote_v2`

```python
def quote_v2(lines, menu, coupons, member):
```

quote_v2(lines, menu, coupons, member) prices a restaurant order. menu is a non-empty dict name (str) -> [price, vat_rate, category]: price an int >= 0 in minor units that already INCLUDES VAT, vat_rate one of the ints 0, 5, 15, 20 (percent) and category a non-empty str without ':'. lines is a non-empty list of [name, qty] (name a key of menu, qty an int 1..99); lines with the same name are merged by adding their quantities (the merged line keeps the position of the first one), and the merged quantities of all lines must add up to at most 999 units. coupons is a list of at most two str, member a bool. ValueError for any violation (a bool never counts as an int).
Amounts: line_total = price * merged qty; subtotal = the sum of the line totals. Coupons (each is stripped of surrounding whitespace first): 'PCT<n>' (n written as one or two ASCII digits, 1 <= n <= 50), 'OFF<m>' (m ASCII digits, m >= 1) and 'CAT:<category>:<n>' (n one to three ASCII digits, 1 <= n <= 100; the category is compared case-sensitively and must be the category of at least one menu entry, even one that is not in the order); the keywords PCT, OFF and CAT are case-insensitive. Any other coupon is invalid. Two coupons are allowed only when they are one percentage-type coupon ('PCT' or 'CAT') and one 'OFF'; two percentage-type coupons, or two 'OFF' coupons, are invalid. Discounts are computed in this order, each on what is left: (1) member discount = subtotal // 20 when member is true, else 0; let rest = subtotal - member discount. (2) percentage-type coupon: 'PCT<n>' gives rest * n // 100; 'CAT:<c>:<n>' gives min(S_c * n // 100, rest), where S_c is the sum of the line totals of the lines whose menu category is c. (3) 'OFF<m>' gives min(m, rest - percentage discount). discount = the three added up; total = subtotal - discount.
VAT: the discount is shared out over the lines in proportion to their line totals, by the largest-remainder method: each line gets floor(discount * line_total / subtotal); the units still missing are given one each to the lines with the largest remainders (discount * line_total) % subtotal, ties going to the earlier line (nothing is shared when discount or subtotal is 0). A line's amount after discount a = line_total - its share. The VAT contained in a line is a * r / (100 + r) with r the line's vat_rate, rounded to the nearest integer, exact halves rounding UP. vat = the sum of the lines' VAT; net = total - vat.
Result: a dict with the keys 'subtotal', 'discount', 'member_discount', 'coupon_discount' (the discounts of steps 2 and 3 together), 'total', 'vat', 'net' and 'lines' (a list, in merged order, of [name, qty, line_total, amount_after_discount, vat]).

Examples:
- quote_v2([["burger", 2], ["cola", 3], ["water", 1]], {"burger": [2500, 15, "food"], "cola": [500, 5, "drink"], "water": [300, 0, "drink"], "wrap": [1800, 15, "food"], "kunafa": [1200, 5, "dessert"]}, ["PCT10", "OFF200"], true)  ->  {"subtotal": 6800, "discount": 1186, "member_discount": 340, "coupon_discount": 846, "total": 5614, "vat": 597, "net": 5017, "lines": [["burger", 2, 5000, 4128, 538], ["cola", 3, 1500, 1238, 59], ["water", 1, 300, 248, 0]]}
- quote_v2([["burger", 1], ["burger", 1], ["kunafa", 1]], {"burger": [2500, 15, "food"], "cola": [500, 5, "drink"], "water": [300, 0, "drink"], "wrap": [1800, 15, "food"], "kunafa": [1200, 5, "dessert"]}, ["cat:dessert:50"], false)  ->  {"subtotal": 6200, "discount": 600, "member_discount": 0, "coupon_discount": 600, "total": 5600, "vat": 641, "net": 4959, "lines": [["burger", 2, 5000, 4516, 589], ["kunafa", 1, 1200, 1084, 52]]}
- quote_v2([["cola", 1]], {"burger": [2500, 15, "food"], "cola": [500, 5, "drink"], "water": [300, 0, "drink"], "wrap": [1800, 15, "food"], "kunafa": [1200, 5, "dessert"]}, ["PCT10", "PCT20"], false)  ->  raises ValueError
- quote_v2([["water", 3], ["wrap", 1]], {"burger": [2500, 15, "food"], "cola": [500, 5, "drink"], "water": [300, 0, "drink"], "wrap": [1800, 15, "food"], "kunafa": [1200, 5, "dessert"]}, [" off100 "], true)  ->  {"subtotal": 2700, "discount": 235, "member_discount": 135, "coupon_discount": 100, "total": 2465, "vat": 214, "net": 2251, "lines": [["water", 3, 900, 822, 0], ["wrap", 1, 1800, 1643, 214]]}

### 18. `wa_chunk`

```python
def wa_chunk(text, limit):
```

wa_chunk(text, limit) splits a long message into numbered parts that each fit a chat-message limit and returns a list of str. text is a str with at least one non-whitespace character (text.strip() is not empty) and at most 20000 characters; limit is an int (a bool never counts as an int) with 20 <= limit <= 4096. All lengths are counted with len(). ValueError for any violation of this, and also when no consistent number of parts exists (see below).
If len(text) <= limit the result is [text] exactly as given (no numbering, no stripping).
Otherwise the message is cut into n parts, n >= 2, and part number i (1-based) is its piece of text followed by the suffix ' (i/n)': a space, an opening parenthesis, i, a slash, n and a closing parenthesis, the numbers in decimal without padding. The room of part i is limit - len(suffix_i); a piece never exceeds its room, so a part never exceeds `limit`.
For a given n the pieces are produced greedily from `rest`, which starts as text.lstrip() (str.lstrip(): all leading whitespace is removed). While rest is not empty, make part i = 1, 2, 3, ...: the procedure FAILS for this n if i > n or if the room of part i is smaller than 1. If len(rest) <= room, the piece is rest.rstrip() and rest becomes empty. Otherwise a cut position p with 1 <= p <= room is chosen as follows. Break positions come in three kinds, listed from the most to the least preferred: kind 1, positions p >= 2 where rest[p-2:p] == '\n\n' (the cut comes right after a blank line); kind 2, positions where rest[p-1] == '\n'; kind 3, positions where rest[p-1] == ' ' (a plain space only). Take the most preferred kind that has at least one position in 1..room and, within that kind, the LARGEST such position; if no kind has a position, p = room. The piece is rest[:p].rstrip() and rest becomes rest[p:].lstrip() (so no part starts or ends with whitespace and no part is empty). When rest is empty the procedure succeeds for this n if exactly n parts were made, otherwise it fails.
The number of parts n is the smallest integer in 2..9999 for which the procedure succeeds (if there is none: ValueError), and part i of the result is piece_i + suffix_i.

Examples:
- wa_chunk("hello", 20)  ->  ["hello"]
- wa_chunk("  hi  ", 20)  ->  ["  hi  "]
- wa_chunk("   ", 100)  ->  raises ValueError
- wa_chunk("x", 10)  ->  raises ValueError
- wa_chunk("aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", 20)  ->  ["aaaaaaaaaaaaaa (1/4)", "aaaaaaaaaaaaaa (2/4)", "aaaaaaaaaaaaaa (3/4)", "aaaaaaaa (4/4)"]
- wa_chunk("Dear customer,\n\nYour order is ready for pickup.\nPlease bring the receipt. Thanks!", 40)  ->  ["Dear customer, (1/3)", "Your order is ready for pickup. (2/3)", "Please bring the receipt. Thanks! (3/3)"]
- wa_chunk("word word word word word word word word word word word word word word ", 24)  ->  ["word word word (1/5)", "word word word (2/5)", "word word word (3/5)", "word word word (4/5)", "word word (5/5)"]
- wa_chunk("one two three four five six seven eight nine ten", 25)  ->  ["one two three four (1/3)", "five six seven (2/3)", "eight nine ten (3/3)"]

### 19. `refund_alloc`

```python
def refund_alloc(lines, discount, refunds):
```

refund_alloc(lines, discount, refunds) prices an order and computes what a partial refund gives back. lines is a list of 1..30 entries [sku, qty, price, tax_bp]: sku a non-empty str (all different), qty an int 1..1000, price an int 0..10000000 (minor units, per unit) and tax_bp an int 0..5000 (the tax rate in basis points: 1500 is 15%). discount is None, or ['pct', bp] with bp an int 0..10000 (basis points of the subtotal), or ['fixed', amount] with amount an int >= 0 that is not larger than the subtotal. refunds is a list (possibly empty) of [sku, k]: sku names a line (each sku at most once) and k is an int with 1 <= k <= the quantity of that line. A bool never counts as an int; every list must have exactly the stated number of entries. ValueError for any violation.
Computation, all in integers. gross_i = qty_i * price_i and the subtotal S is their sum. The total discount D is 0 for None; for 'pct' it is (S * bp + 5000) // 10000 (rounded half up); for 'fixed' it is amount. D is shared among the lines in proportion to gross_i by the largest-remainder method: share_i = D * gross_i // S and rem_i = D * gross_i % S when S > 0 (when S == 0 then D is 0 and every share is 0); the units still missing, D - sum(share_i), are given one each to the lines with the largest rem_i, ties going to the lower line index. net_i = gross_i - share_i (the discount is shared before tax) and tax_i = (net_i * tax_bp_i + 5000) // 10000 (rounded half up). The order total is the sum of net_i + tax_i.
A refund of k units of line i gives back parts of net_i and of tax_i. For an amount A (net_i or tax_i) the qty_i units of the line are priced as follows: every unit costs A // qty_i and the LAST A % qty_i units cost one more; a refund of k units returns the sum of the FIRST k units (so refunding every unit returns A exactly, and refunding one unit of a line whose remainder is not zero returns the cheaper amount).
Result: a dict {'order_total': int, 'refund': [[sku, net, tax], ...] in the order of `refunds`, 'refund_total': the sum of every returned net and tax}.

Examples:
- refund_alloc([["pizza", 3, 333, 1500], ["cola", 2, 150, 500], ["kunafa", 1, 1000, 0]], ["pct", 1250], [["pizza", 2]])  ->  {"order_total": 2156, "refund": [["pizza", 582, 87]], "refund_total": 669}
- refund_alloc([["a", 1, 100, 0], ["b", 1, 100, 0], ["c", 1, 100, 0]], ["fixed", 100], [["a", 1], ["c", 1]])  ->  {"order_total": 200, "refund": [["a", 66, 0], ["c", 67, 0]], "refund_total": 133}
- refund_alloc([["x", 4, 25, 1900]], null, [["x", 1], ["x", 2]])  ->  raises ValueError
- refund_alloc([["x", 4, 25, 1900]], ["fixed", 101], [])  ->  raises ValueError
- refund_alloc([["x", 1, 0, 0]], ["pct", 5000], [["x", 1]])  ->  {"order_total": 0, "refund": [["x", 0, 0]], "refund_total": 0}

### 20. `expr_eval`

```python
def expr_eval(expr, vars):
```

expr_eval(expr, vars) evaluates an integer expression of a small workflow language and returns an int. expr is a str of at most 500 characters and vars is a dict; ValueError for anything else, for any syntax error and for the run-time errors listed below.
Tokens. Only ' ' and the tab character may separate tokens; any other character that is not part of a token is an error. An integer literal is a maximal run of ASCII digits: it must be '0' or must not start with '0', it must not exceed 10**18 and it must not be directly followed by a letter or underscore ('12ab' and '007' are errors). A name is a path of one or more identifier segments separated by single dots, a segment being an ASCII letter or underscore followed by ASCII letters, digits or underscores; the whole token 'and', 'or' or 'not' (a path of one segment) is a keyword, any other path is a variable path (so 'a.and' is a variable path). Operators: ** == != <= >= < > + - * / % ( ) , ? : (the longest match counts: '**' is one operator and so is '<=').
Grammar, from the loosest binding to the tightest. (1) the ternary 'c ? a : b', right-associative ('p ? x : q ? y : z' groups to the right); c is an 'or' expression and a and b are full expressions of this same kind. (2) 'or', left-associative. (3) 'and', left-associative. (4) prefix 'not', which may be repeated ('not not x'); it is allowed only where an 'and' operand may start (so '1 + not 2' is an error, '1 + (not 2)' is fine). (5) comparison: at most ONE comparison operator (== != < <= > >=) per comparison, a chain such as '1 < 2 < 3' or '1 == 1 == 1' is an error. (6) '+' and '-', left-associative. (7) '*', '/' and '%', left-associative. (8) prefix '-' and '+', which may be repeated. (9) '**', right-associative ('2 ** 3 ** 2' is 2 ** (3 ** 2)); its right operand may itself carry prefix signs ('2 ** -1' parses) but its left operand is a primary, so '-2 ** 2' is -(2 ** 2) = -4. Primaries: an integer literal, a variable path, a parenthesised expression, or a call min(...) or max(...) (one or more arguments) or abs(x) (exactly one argument), the arguments being full expressions separated by commas. A path followed by '(' must be exactly min, max or abs, otherwise error; min, max and abs that are not followed by '(' are ordinary variable paths. The text must be exactly one expression: anything left over is an error.
Values. Every value is an int. A comparison, 'not', 'and' and 'or' give 1 or 0 and treat any non-zero value as true. '/' is integer division that truncates toward zero ('7 / -2' is -3 and '-7 / 2' is -3) and '%' is the remainder with the sign of the left operand, so that a == (a / b) * b + a % b ('7 % -3' is 1 and '-7 % 3' is -1); a zero right operand of '/' or '%' is an error. '**' needs a right operand >= 0 (otherwise error) and is an error when the left operand has an absolute value above 1 and the exponent is above 62. Every result of an arithmetic operator and of a variable must have an absolute value <= 10**18, otherwise error. A variable path is looked up in `vars` segment by segment: each step needs a dict that contains the segment, and the final value must be an int (a bool is not an int) - a missing key, a step through a non-dict or a final value of another type is an error.
Evaluation is lazy. 'and' does not evaluate its right operand when the left one is 0, 'or' does not when the left one is non-zero, the ternary evaluates only the chosen branch, and an operand that is not evaluated may contain missing variables, divisions by zero or overflow without any error; but the whole text is always parsed first, so a syntax error anywhere is an error even inside an operand that is never evaluated (an integer literal above 10**18 is a syntax error wherever it is). The arguments of min, max and abs are all evaluated, from left to right.

Examples:
- expr_eval("-2 ** 2", {})  ->  -4
- expr_eval("7 / -2 + 7 % -3", {})  ->  -2
- expr_eval("1 ? 2 : 1 / 0", {})  ->  2
- expr_eval("0 and 1 / 0", {})  ->  0
- expr_eval("1 < 2 < 3", {})  ->  raises ValueError
- expr_eval("a.b * 3", {"a": {"b": 4}})  ->  12
- expr_eval("min(4, 2 + 3, c)", {"c": 9})  ->  4
- expr_eval("2 ** 3 ** 2", {})  ->  512
- expr_eval("not 0 + 1", {})  ->  0
- expr_eval("007", {})  ->  raises ValueError

## Reminder
One ```python block. All 20 functions. Standard library only. No text outside the block.
