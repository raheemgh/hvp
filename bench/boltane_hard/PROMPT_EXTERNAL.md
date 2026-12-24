# Task: the order-processing back-end of a WhatsApp restaurant bot

You are a senior Python engineer. A restaurant software company needs the six pure functions below for the back-end of its WhatsApp ordering bot (kitchen scheduling, loyalty points, stock allocation, spreadsheet ranges, invoices and a job scheduler). Implement all six in ONE Python file.

## Rules
- Python 3.11, standard library only. Allowed modules: re, math, itertools, functools, collections, bisect, string, datetime, heapq. Nothing else may be imported.
- Use exactly the function names and parameter names given. Every function is pure and deterministic: no input/output, no printing, no global mutable state, no randomness, no reading the clock.
- Inputs and outputs are plain JSON-like values (str, int, float, bool, None, list, dict). Return lists (never tuples) wherever a list is described, and dicts with exactly the keys described.
- Money is always an integer number of minor units (for example halalas or cents); never use floating point for money.
- Where a specification says ValueError, raise exactly ValueError (not a subclass, not another exception type).
- The specifications are complete: every behaviour that will be checked is determined by the text and the examples. Follow them literally, including the order in which checks are made.
- Your code will be run against a large hidden test-suite for each function (ordinary inputs, boundary values and invalid inputs). Correctness on that suite is the only thing that counts.
- The examples are authoritative. If your reading of the text ever disagrees with an example, the example wins.

## Answer format
Reply with exactly ONE fenced code block (```python ... ```) containing the complete file with all six functions, and nothing outside the block. No explanations, no test code, no usage examples. One attempt: you cannot ask questions.

## The six functions

### 1. `cron_next`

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

### 2. `kitchen_plan`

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

### 3. `loyalty_ledger`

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

### 4. `inventory_alloc`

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

### 5. `a1_range`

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

### 6. `quote_v2`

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

## Reminder
One ```python block. All six functions. Standard library only. No text outside the block.
