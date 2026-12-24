# Task: the order-processing back-end of a WhatsApp restaurant bot

You are a senior Python engineer. A restaurant software company needs the three pure functions below for the back-end of its WhatsApp ordering bot (splitting long messages, refunds of partly returned orders and a small expression language for its workflows). Implement all three in ONE Python file.

## Rules
- Python 3.11, standard library only. Allowed modules: re, math, itertools, functools, collections, bisect, string, datetime, heapq, fractions. Nothing else may be imported.
- Use exactly the function names and parameter names given. Every function is pure and deterministic: no input/output, no printing, no global mutable state, no randomness, no reading the clock.
- Inputs and outputs are plain JSON-like values (str, int, float, bool, None, list, dict). Return lists (never tuples) wherever a list is described, and dicts with exactly the keys described.
- Money is always an integer number of minor units (for example halalas or cents); never use floating point for money.
- Where a specification says ValueError, raise exactly ValueError (not a subclass, not another exception type).
- The specifications are complete: every behaviour that will be checked is determined by the text and the examples. Follow them literally, including the order in which checks are made.
- Your code will be run against a large hidden test-suite for each function (ordinary inputs, boundary values and invalid inputs). Correctness on that suite is the only thing that counts.
- The examples are authoritative. If your reading of the text ever disagrees with an example, the example wins.

## Answer format
Reply with exactly ONE fenced code block (```python ... ```) containing the complete file with all three functions, and nothing outside the block. No explanations, no test code, no usage examples. One attempt: you cannot ask questions.

## The three functions

### 1. `wa_chunk`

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

### 2. `refund_alloc`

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

### 3. `expr_eval`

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
One ```python block. All three functions. Standard library only. No text outside the block.
