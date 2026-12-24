# Task: the order-processing back-end of a WhatsApp restaurant bot

You are a senior Python engineer. A restaurant software company needs the eleven pure functions below for its WhatsApp ordering bot (customers write orders in Arabic or English, the bot prices them, checks opening hours and schedules the kitchen). Implement all eleven in ONE Python file.

## Rules
- Python 3.11, standard library only. Allowed modules: re, math, itertools, functools, collections, bisect, string. Nothing else may be imported.
- Use exactly the function names and parameter names given. Every function is pure and deterministic: no input/output, no printing, no global mutable state, no randomness, no reading the clock.
- Inputs and outputs are plain JSON-like values (str, int, float, bool, None, list, dict). Return lists (never tuples) wherever a list is described, and dicts with exactly the keys described.
- Money is always an integer number of minor units (for example halalas or cents); never use floating point for money.
- Where a specification says ValueError, raise exactly ValueError (not a subclass, not another exception type).
- The specifications are complete: every behaviour that will be checked is determined by the text and the examples. Follow them literally, including the order in which checks are made.
- Your code will be run against a large hidden test-suite for each function (ordinary inputs, boundary values and invalid inputs). Correctness on that suite is the only thing that counts.
- The examples are authoritative. If your reading of the text ever disagrees with an example, the example wins.

## Answer format
Reply with exactly ONE fenced code block (```python ... ```) containing the complete file with all eleven functions, and nothing outside the block. No explanations, no test code, no usage examples. One attempt: you cannot ask questions.

## The eleven functions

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

## Reminder
One ```python block. All eleven functions. Standard library only. No text outside the block.
