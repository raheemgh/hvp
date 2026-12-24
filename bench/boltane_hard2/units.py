"""BOLTANE-HARD2: unit definitions (spec text, golden examples, hidden-test generators). Three units harder than BOLTANE-HARD: every clause of the text is
checked, and the clauses interact (two nested searches, exact integer allocation, a small language with lazy evaluation).
One source of truth. Everything a model sees is in SPEC + GOLDEN; the hidden inputs are never shown."""
import random

import reference as R

ALLOWED_IMPORTS = ["re", "math", "itertools", "functools", "collections", "bisect", "string", "datetime", "heapq", "fractions"]

SPEC = {
    "wa_chunk": (
        "wa_chunk(text, limit) splits a long message into numbered parts that each fit a chat-message limit and returns a list of str. text is a str with at "
        "least one non-whitespace character (text.strip() is not empty) and at most 20000 characters; limit is an int (a bool never counts as an int) with "
        "20 <= limit <= 4096. All lengths are counted with len(). ValueError for any violation of this, and also when no consistent number of parts exists "
        "(see below).\n"
        "If len(text) <= limit the result is [text] exactly as given (no numbering, no stripping).\n"
        "Otherwise the message is cut into n parts, n >= 2, and part number i (1-based) is its piece of text followed by the suffix ' (i/n)': a space, an "
        "opening parenthesis, i, a slash, n and a closing parenthesis, the numbers in decimal without padding. The room of part i is limit - len(suffix_i); a "
        "piece never exceeds its room, so a part never exceeds `limit`.\n"
        "For a given n the pieces are produced greedily from `rest`, which starts as text.lstrip() (str.lstrip(): all leading whitespace is removed). While "
        "rest is not empty, make part i = 1, 2, 3, ...: the procedure FAILS for this n if i > n or if the room of part i is smaller than 1. If len(rest) <= "
        "room, the piece is rest.rstrip() and rest becomes empty. Otherwise a cut position p with 1 <= p <= room is chosen as follows. Break positions come in "
        "three kinds, listed from the most to the least preferred: kind 1, positions p >= 2 where rest[p-2:p] == '\\n\\n' (the cut comes right after a blank "
        "line); kind 2, positions where rest[p-1] == '\\n'; kind 3, positions where rest[p-1] == ' ' (a plain space only). Take the most preferred kind that "
        "has at least one position in 1..room and, within that kind, the LARGEST such position; if no kind has a position, p = room. The piece is "
        "rest[:p].rstrip() and rest becomes rest[p:].lstrip() (so no part starts or ends with whitespace and no part is empty). When rest is empty the "
        "procedure succeeds for this n if exactly n parts were made, otherwise it fails.\n"
        "The number of parts n is the smallest integer in 2..9999 for which the procedure succeeds (if there is none: ValueError), and part i of the result "
        "is piece_i + suffix_i."),
    "refund_alloc": (
        "refund_alloc(lines, discount, refunds) prices an order and computes what a partial refund gives back. lines is a list of 1..30 entries "
        "[sku, qty, price, tax_bp]: sku a non-empty str (all different), qty an int 1..1000, price an int 0..10000000 (minor units, per unit) and tax_bp an "
        "int 0..5000 (the tax rate in basis points: 1500 is 15%). discount is None, or ['pct', bp] with bp an int 0..10000 (basis points of the subtotal), or "
        "['fixed', amount] with amount an int >= 0 that is not larger than the subtotal. refunds is a list (possibly empty) of [sku, k]: sku names a line "
        "(each sku at most once) and k is an int with 1 <= k <= the quantity of that line. A bool never counts as an int; every list must have exactly the "
        "stated number of entries. ValueError for any violation.\n"
        "Computation, all in integers. gross_i = qty_i * price_i and the subtotal S is their sum. The total discount D is 0 for None; for 'pct' it is "
        "(S * bp + 5000) // 10000 (rounded half up); for 'fixed' it is amount. D is shared among the lines in proportion to gross_i by the largest-remainder "
        "method: share_i = D * gross_i // S and rem_i = D * gross_i % S when S > 0 (when S == 0 then D is 0 and every share is 0); the units still missing, "
        "D - sum(share_i), are given one each to the lines with the largest rem_i, ties going to the lower line index. net_i = gross_i - share_i (the "
        "discount is shared before tax) and tax_i = (net_i * tax_bp_i + 5000) // 10000 (rounded half up). The order total is the sum of net_i + tax_i.\n"
        "A refund of k units of line i gives back parts of net_i and of tax_i. For an amount A (net_i or tax_i) the qty_i units of the line are priced as "
        "follows: every unit costs A // qty_i and the LAST A % qty_i units cost one more; a refund of k units returns the sum of the FIRST k units (so "
        "refunding every unit returns A exactly, and refunding one unit of a line whose remainder is not zero returns the cheaper amount).\n"
        "Result: a dict {'order_total': int, 'refund': [[sku, net, tax], ...] in the order of `refunds`, 'refund_total': the sum of every returned net and "
        "tax}."),
    "expr_eval": (
        "expr_eval(expr, vars) evaluates an integer expression of a small workflow language and returns an int. expr is a str of at most 500 characters and "
        "vars is a dict; ValueError for anything else, for any syntax error and for the run-time errors listed below.\n"
        "Tokens. Only ' ' and the tab character may separate tokens; any other character that is not part of a token is an error. An integer literal is a "
        "maximal run of ASCII digits: it must be '0' or must not start with '0', it must not exceed 10**18 and it must not be directly followed by a letter "
        "or underscore ('12ab' and '007' are errors). A name is a path of one or more identifier segments separated by single dots, a segment being an "
        "ASCII letter or underscore followed by ASCII letters, digits or underscores; the whole token 'and', 'or' or 'not' (a path of one segment) is a "
        "keyword, any other path is a variable path (so 'a.and' is a variable path). Operators: ** == != <= >= < > + - * / % ( ) , ? : (the longest match "
        "counts: '**' is one operator and so is '<=').\n"
        "Grammar, from the loosest binding to the tightest. (1) the ternary 'c ? a : b', right-associative ('p ? x : q ? y : z' groups to the right); c is "
        "an 'or' expression and a and b are full expressions of this same kind. (2) 'or', left-associative. (3) 'and', left-associative. (4) prefix 'not', "
        "which may be repeated ('not not x'); it is allowed only where an 'and' operand may start (so '1 + not 2' is an error, '1 + (not 2)' is fine). (5) "
        "comparison: at most ONE comparison operator (== != < <= > >=) per comparison, a chain such as '1 < 2 < 3' or '1 == 1 == 1' is an error. (6) '+' "
        "and '-', left-associative. (7) '*', '/' and '%', left-associative. (8) prefix '-' and '+', which may be repeated. (9) '**', right-associative "
        "('2 ** 3 ** 2' is 2 ** (3 ** 2)); its right operand may itself carry prefix signs ('2 ** -1' parses) but its left operand is a primary, so "
        "'-2 ** 2' is -(2 ** 2) = -4. Primaries: an integer literal, a variable path, a parenthesised expression, or a call min(...) or max(...) (one or "
        "more arguments) or abs(x) (exactly one argument), the arguments being full expressions separated by commas. A path followed by '(' must be "
        "exactly min, max or abs, otherwise error; min, max and abs that are not followed by '(' are ordinary variable paths. The text must be exactly one "
        "expression: anything left over is an error.\n"
        "Values. Every value is an int. A comparison, 'not', 'and' and 'or' give 1 or 0 and treat any non-zero value as true. '/' is integer division "
        "that truncates toward zero ('7 / -2' is -3 and '-7 / 2' is -3) and '%' is the remainder with the sign of the left operand, so that "
        "a == (a / b) * b + a % b ('7 % -3' is 1 and '-7 % 3' is -1); a zero right operand of '/' or '%' is an error. '**' needs a right operand >= 0 "
        "(otherwise error) and is an error when the left operand has an absolute value above 1 and the exponent is above 62. Every result of an "
        "arithmetic operator and of a variable must have an absolute value <= 10**18, otherwise error. A variable path is looked up in `vars` segment by "
        "segment: each step needs a dict that contains the segment, and the final value must be an int (a bool is not an int) - a missing key, a step "
        "through a non-dict or a final value of another type is an error.\n"
        "Evaluation is lazy. 'and' does not evaluate its right operand when the left one is 0, 'or' does not when the left one is non-zero, the ternary "
        "evaluates only the chosen branch, and an operand that is not evaluated may contain missing variables, divisions by zero or overflow without any "
        "error; but the whole text is always parsed first, so a syntax error anywhere is an error even inside an operand that is never evaluated (an "
        "integer literal above 10**18 is a syntax error wherever it is). The arguments of min, max and abs are all evaluated, from left to right."),
}

PARAMS = {"wa_chunk": ["text", "limit"], "refund_alloc": ["lines", "discount", "refunds"], "expr_eval": ["expr", "vars"]}
DIFFICULTY = {"wa_chunk": 0.9, "refund_alloc": 0.85, "expr_eval": 0.9}
ORDER = list(PARAMS)

V = {"a": 7, "b": -3, "c": {"d": 10, "e": 0}, "z": 0, "t": True, "big": 10 ** 18, "s": "x"}
L3 = [["pizza", 3, 333, 1500], ["cola", 2, 150, 500], ["kunafa", 1, 1000, 0]]

GOLDEN = {
    "wa_chunk": [["hello", 20], ["  hi  ", 20], ["   ", 100], ["x", 10], ["a" * 50, 20],
                 ["Dear customer,\n\nYour order is ready for pickup.\nPlease bring the receipt. Thanks!", 40],
                 ["word " * 14, 24], ["one two three four five six seven eight nine ten", 25]],
    "refund_alloc": [[L3, ["pct", 1250], [["pizza", 2]]],
                     [[["a", 1, 100, 0], ["b", 1, 100, 0], ["c", 1, 100, 0]], ["fixed", 100], [["a", 1], ["c", 1]]],
                     [[["x", 4, 25, 1900]], None, [["x", 1], ["x", 2]]],
                     [[["x", 4, 25, 1900]], ["fixed", 101], []],
                     [[["x", 1, 0, 0]], ["pct", 5000], [["x", 1]]]],
    "expr_eval": [["-2 ** 2", {}], ["7 / -2 + 7 % -3", {}], ["1 ? 2 : 1 / 0", {}], ["0 and 1 / 0", {}], ["1 < 2 < 3", {}], ["a.b * 3", {"a": {"b": 4}}],
                  ["min(4, 2 + 3, c)", {"c": 9}], ["2 ** 3 ** 2", {}], ["not 0 + 1", {}], ["007", {}]],
}


def _expect(fn, args):
    try:
        return {"ok": R.ALL[fn](*args)}
    except Exception as e:  # noqa: BLE001 - the reference defines the truth, including its ValueErrors
        return {"exc": type(e).__name__}


# ---- generators ----------------------------------------------------------------------------------------------------------------------------
_WORDS = ["order", "ready", "pickup", "تم", "طلبك", "شكرا", "hello", "a", "of", "the", "delivery", "برجر", "كولا", "x" * 12, "y" * 30, "🍔", "ok."]
_SEPS = [" ", " ", " ", "  ", "\n", "\n\n", "\t", ", ", ". ", " \n", "\n\n\n"]


def _g_wa_chunk(r):
    k = r.random()
    if k < 0.04:
        return [r.choice(["", "  \n ", None, 5, ["a"]]), r.choice([100, 40])]
    limit = r.choice([20, 21, 25, 30, 40, 50, 64, 80, 100, 160, 300])
    if k < 0.08:
        return ["hello world " * 3, r.choice([19, 4097, True, "40", 40.5, None])]
    n_words = r.choice([1, 3, 8, 15, 30, 60, 120, 250])
    parts = []
    for _ in range(n_words):
        parts.append(r.choice(_WORDS))
        parts.append(r.choice(_SEPS))
    text = "".join(parts)
    if r.random() < 0.3:
        text = r.choice(["", " ", "\n", "  \t"]) + text
    if r.random() < 0.3:
        text = text + r.choice(["", " ", "\n\n", "  "])
    if text.strip() == "":
        text = "x" + text
    return [text, limit]


def _g_refund_alloc(r):
    n = r.choice([1, 1, 2, 3, 3, 4, 5, 8])
    lines = []
    for i in range(n):
        lines.append([f"s{i}", r.choice([1, 1, 2, 3, 4, 5, 7, 12]), r.choice([0, 1, 33, 100, 250, 333, 999, 1250, 2599, r.randint(0, 5000)]),
                      r.choice([0, 500, 1500, 1900, 2000, 5000, r.randint(0, 5000)])])
    subtotal = sum(q * p for _, q, p, _ in lines)
    d = r.random()
    if d < 0.25:
        disc = None
    elif d < 0.65:
        disc = ["pct", r.choice([0, 1, 50, 333, 500, 1250, 3333, 5000, 9999, 10000, r.randint(0, 10000)])]
    else:
        disc = ["fixed", r.choice([0, 1, 2, 3, subtotal, r.randint(0, subtotal) if subtotal else 0])]
    refunds = []
    for ln in lines:
        if r.random() < 0.6:
            refunds.append([ln[0], r.randint(1, ln[1])])
    r.shuffle(refunds)
    e = r.random()
    if e < 0.06 and refunds:
        refunds.append(list(refunds[0]))
    elif e < 0.10:
        refunds.append(["nope", 1])
    elif e < 0.14 and refunds:
        refunds[0][1] = 0
    elif e < 0.18 and refunds:
        refunds[0][1] = [ln for ln in lines if ln[0] == refunds[0][0]][0][1] + 1
    elif e < 0.21:
        disc = ["fixed", subtotal + 1]
    elif e < 0.23:
        lines[0][1] = True
    elif e < 0.25:
        lines[0][3] = 5001
    elif e < 0.27:
        disc = ["off", 100]
    elif e < 0.29:
        disc = ["pct", 10001]
    elif e < 0.31:
        lines.append(list(lines[0]))
    return [lines, disc, refunds]


_ATOMS = ["0", "1", "2", "3", "7", "10", "a", "b", "c.d", "c.e", "z", "big", "999999999999", "min(a, b)", "max(1, 2, 3)", "abs(b)", "abs(a - 10)"]
_BIN = ["+", "-", "*", "/", "%", "**", "==", "!=", "<", "<=", ">", ">=", "and", "or"]


def _expr(r, depth):
    if depth <= 0 or r.random() < 0.25:
        return r.choice(_ATOMS)
    k = r.random()
    if k < 0.55:
        return f"{_expr(r, depth - 1)} {r.choice(_BIN)} {_expr(r, depth - 1)}"
    if k < 0.65:
        return f"({_expr(r, depth - 1)})"
    if k < 0.75:
        return f"{r.choice(['-', '+', 'not ', '- ', 'not not '])}{_expr(r, depth - 1)}"
    if k < 0.88:
        return f"{_expr(r, depth - 1)} ? {_expr(r, depth - 1)} : {_expr(r, depth - 1)}"
    return f"{r.choice(['min', 'max'])}({_expr(r, depth - 1)}, {_expr(r, depth - 1)})"


_NOISE = [" ", "(", ")", "*", "-", "1", "a", "?", ":", "=", "!", ",", ".", "٣", "\n", "and", "007", "1a", "min()", "abs(1, 2)", "c.", "a b", "<"]


def _g_expr_eval(r):
    env = {"a": r.choice([7, 0, -3, 1]), "b": r.choice([-3, 5, 0, 2]), "c": {"d": r.choice([10, -4, 0]), "e": r.choice([0, 1, 6])}, "z": 0, "big": 10 ** 18}
    e = _expr(r, r.choice([1, 2, 3, 4]))
    if r.random() < 0.25:
        pos = r.randrange(len(e) + 1)
        e = e[:pos] + r.choice(_NOISE) + e[pos:] if r.random() < 0.7 else e[:pos] + e[pos + 1:]
    k = r.random()
    if k < 0.03:
        env = {"a": True, "b": 2, "c": {"d": 1, "e": 2}, "z": 0, "big": 1}
    elif k < 0.05:
        env["c"] = 5
    return [e, env]


GEN = {fn: globals()["_g_" + fn] for fn in ORDER}

def _wa_edge():
    out = [list(a) for a in GOLDEN["wa_chunk"]]
    out += [["   ", 100], ["hi", 4096], ["hi", 4097], ["hi", 19], ["hi", 20], ["a" * 20000, 4096], ["a" * 20001, 4096], ["ab " * 6666 + "x", 4096], [" " * 30 + "hello", 20], ["hello" + " " * 30, 20],
            [" " * 3 + "hello world", 20], ["x" * 20, 20], ["x" * 21, 20], ["x" * 20 + " ", 20], [" " + "x" * 20, 20], ["x" * 19 + " y", 20], ["abc\n\ndef", 20], ["a" * 25, 20],
            ["first paragraph here\n\nsecond one goes on\nand on and on again.", 30], ["aaaa bbbb\ncccc dddd\n\neeee ffff gggg hhhh", 22],
            ["aaaa\n\nbbbb\n\ncccc\n\ndddd\n\neeee", 24], ["aaaa\nbbbb\ncccc\ndddd\neeee ffff", 21], ["aa bb cc dd ee ff gg hh ii jj kk ll mm nn oo pp", 20],
            ["line one\n\n\n\nline two is a bit longer than the limit", 24], ["tab\tseparated\twords\tonly\there\tand\tthere\tagain\tnow", 22],
            ["\n\n\nstart with blank lines and then some words to cut", 24], ["trailing blank lines are stripped from the last part\n\n\n", 24],
            ["spaces   inside   words   stay   together   mostly   ok   yes", 25], ["x " * 50, 20], ["\u0627\u0644\u0633\u0644\u0627\u0645 \u0639\u0644\u064a\u0643\u0645 " * 12, 30]]
    out += [["word " * k, 24] for k in range(1, 70, 3)] + [["word " * k, 20] for k in (30, 31, 32, 33, 60, 61)]
    out += [["w" * 7 + " " * (k % 3 + 1)] * 1 + [20] for k in range(10)]
    out += [["abcdefgh ijklmnop qrstuvwx " * k, 21] for k in (1, 2, 3, 5, 9, 12, 20, 40)]
    out += [[("abcdefgh " * 12 + "\n\n") * k, 40] for k in (1, 2, 5, 11)]
    return out


def _refund_edge():
    out = [list(a) for a in GOLDEN["refund_alloc"]]
    eq3 = [["a", 1, 100, 0], ["b", 1, 100, 0], ["c", 1, 100, 0]]
    out += [[eq3, ["fixed", 1], [["a", 1], ["b", 1], ["c", 1]]], [eq3, ["fixed", 2], [["c", 1], ["b", 1], ["a", 1]]], [eq3, ["fixed", 100], [["a", 1], ["c", 1]]],
            [eq3, ["pct", 3333], [["a", 1], ["b", 1], ["c", 1]]], [eq3, ["fixed", 300], [["a", 1]]], [eq3, ["fixed", 301], []], [eq3, ["fixed", 0], [["b", 1]]],
            [[["a", 1, 0, 0], ["b", 1, 333, 0], ["c", 1, 333, 0]], ["fixed", 1], [["a", 1], ["b", 1], ["c", 1]]],
            [[["a", 2, 0, 1500], ["b", 1, 333, 0], ["c", 1, 333, 0]], ["pct", 1], [["a", 1], ["b", 1]]],
            [[["a", 1, 0, 0]], None, [["a", 1]]], [[["a", 1, 0, 0]], ["fixed", 0], []], [[["a", 1, 0, 0]], ["fixed", 1], []], [[["a", 1, 0, 0]], ["pct", 10000], [["a", 1]]],
            [[["a", 1, 1, 5000]], ["pct", 5000], [["a", 1]]], [[["a", 1, 1, 5000]], None, [["a", 1]]], [[["a", 1, 1, 4999]], None, [["a", 1]]], [[["a", 1, 3, 1666]], None, [["a", 1]]],
            [[["a", 3, 1, 0]], ["pct", 5000], [["a", 1]]], [[["a", 1, 1, 0]], ["pct", 5000], [["a", 1]]], [[["a", 3, 5, 0]], ["pct", 5000], [["a", 2]]],
            [[["a", 7, 1, 1500]], ["fixed", 3], [["a", 1]]], [[["a", 7, 1, 1500]], ["fixed", 3], [["a", 3]]], [[["a", 7, 1, 1500]], ["fixed", 3], [["a", 6]]], [[["a", 7, 1, 1500]], ["fixed", 3], [["a", 7]]],
            [[["a", 5, 7, 2000]], ["pct", 1250], [["a", 1]]], [[["a", 5, 7, 2000]], ["pct", 1250], [["a", 4]]], [[["a", 5, 7, 2000]], ["pct", 1250], [["a", 5]]],
            [[["a", 1000, 10000000, 5000]], ["pct", 10000], [["a", 1000]]], [[["a", 1000, 10000000, 5000]], ["pct", 9999], [["a", 999]]], [[["a", 1000, 10000000, 5000]], ["fixed", 10 ** 10], [["a", 1]]],
            [[["a", 1001, 1, 0]], None, []], [[["a", 0, 1, 0]], None, []], [[["a", 1, 1, 5001]], None, []], [[["a", 1, 1, -1]], None, []], [[["a", 1, -1, 0]], None, []],
            [[["a", 1, 10000001, 0]], None, []], [[["", 1, 1, 0]], None, []], [[[5, 1, 1, 0]], None, []], [[["a", 1, 1]], None, []], [[["a", 1, 1, 0, 0]], None, []],
            [[], None, []], [[["a", 1, 1, 0]] * 2, None, []], [[[f"s{i}", 1, 1, 0] for i in range(30)], ["pct", 1000], [["s0", 1], ["s29", 1]]], [[[f"s{i}", 1, 1, 0] for i in range(31)], None, []],
            [[["a", 1, 1, 0]], None, [["a", 0]]], [[["a", 1, 1, 0]], None, [["a", 2]]], [[["a", 1, 1, 0]], None, [["b", 1]]], [[["a", 1, 1, 0]], None, [["a", 1], ["a", 1]]],
            [[["a", 1, 1, 0]], None, [["a", True]]], [[["a", 1, 1, 0]], None, [["a", 1.5]]], [[["a", 1, 1, 0]], None, [["a"]]], [[["a", 1, 1, 0]], None, "a"],
            [[["a", 1, 1, 0]], ["pct", 10001], []], [[["a", 1, 1, 0]], ["pct", -1], []], [[["a", 1, 1, 0]], ["fixed", -1], []], [[["a", 1, 1, 0]], ["fixed", 1], []],
            [[["a", 1, 1, 0]], ["fixed", 2], []], [[["a", 1, 1, 0]], ["pct", True], []], [[["a", 1, 1, 0]], ["off", 1], []], [[["a", 1, 1, 0]], ["pct"], []], [[["a", 1, 1, 0]], 5, []],
            [[["a", True, 1, 0]], None, []], [[["a", 1, True, 0]], None, []], [[["a", 1, 1, True]], None, []], [[["a", 1.5, 1, 0]], None, []], [[["a", 1, 1, 0]], None, []],
            [[["a", 2, 100, 1500], ["b", 3, 100, 1500]], ["pct", 5000], [["b", 2], ["a", 1]]], [[["a", 2, 100, 1500], ["b", 3, 100, 1500]], ["pct", 5000], [["a", 1], ["b", 2]]],
            [[["s0", 1, 0, 1500], ["s1", 1, 1, 1500], ["s2", 1, 1, 1500]], ["fixed", 1], [["s0", 1], ["s1", 1], ["s2", 1]]],
            [[["s0", 3, 0, 0], ["s1", 1, 1, 1500], ["s2", 1, 1, 1500]], ["fixed", 1], [["s0", 1], ["s1", 1], ["s2", 1]]]]
    return out


def _expr_edge():
    out = [list(a) for a in GOLDEN["expr_eval"]]
    e = lambda x, v=None: [x, V if v is None else v]  # noqa: E731
    out += [e(x) for x in ["7 / -2", "-7 / 2", "-7 / -2", "7 / 2", "0 / 5", "-1 / 2", "7 % -3", "-7 % 3", "-7 % -3", "7 % 3", "0 % 5", "5 / 0", "5 % 0", "-2 ** 2", "(-2) ** 2",
                    "2 ** 3 ** 2", "2 ** -1", "2 ** 0", "0 ** 0", "-2 ** -0", "--2", "- -2", "+-2", "-+2", "2 ** 62", "2 ** 63", "1 ** 1000000", "-1 ** 3", "0 ** 100",
                    "0 and 1 / 0", "1 or 1 / 0", "1 and 1 / 0", "0 or 1 / 0", "1 ? 2 : 1 / 0", "0 ? 1 / 0 : 3", "0 ? 1 : 0 ? 2 : 3", "1 ? 0 ? 5 : 6 : 7", "1 ? 2 : 3 ? 4 : 5",
                    "0 and nope", "1 or nope", "1 ? 2 : nope", "0 ? nope : 4", "0 and 1000000000000000001", "1 or 1000000000000000001", "0 and (1 +)", "1 ? 2 : (",
                    "1000000000000000000", "1000000000000000001", "big", "big + 1", "big * 2", "big * big", "-big", "-big - 1", "big - big", "big / 3", "big % 7", "999999999 * 999999999 * 999999999",
                    "10 ** 18", "10 ** 19", "2 ** 100", "big ** 1", "big ** 2", "1 < 2 < 3", "1 == 1 == 1", "3 > 2 > 1", "1 < 2 == 1", "(1 < 2) < 3", "1 < (2 < 3)", "1 < 2 and 2 < 3",
                    "not 0", "not 5", "not not 5", "not 0 + 1", "not 1 + 1", "not 1 == 2", "1 + not 2", "1 + (not 2)", "- not 1", "not -1", "1 and not 0", "not 0 and 0", "not 0 or 0",
                    "1 < 2 ? 10 : 20", "1 or 0 ? 5 : 6", "0 or 0 ? 5 : 6", "1 and 0 ? 5 : 6", "not 1 ? 5 : 6", "1 ? 2", "1 ? : 3", "? 1 : 2", "1 : 2", "1 ? 2 : 3 :",
                    "5 and 3", "5 or 0", "0 or 0", "0 and 0", "2 and 3 and 0", "2 or 3 or 0", "0 or 0 or 7", "3 == 3", "3 != 3", "3 <= 3", "3 >= 4", "-3 < -2", "a == a", "a != b",
                    "a", "b", "c.d", "c.e", "z", "c", "a.b", "a.b.c", "c.d.e", "c.x", "nope", "t", "t + 1", "s", "s + 1", "a.", ".a", "a..b", "a.1", "1.5", "a . b", "c. d",
                    "min(1)", "max(5)", "min(a)", "max(c.d)", "min(-big)", "max(0 and 1 / 0)", "min(1 ? 2 : 3)", "min(min(1))", "max(abs(-3))", "min(3, 1, 2)", "max(3, 1, 2)", "max(a, b, 5)", "min()", "max()", "abs(-5)", "abs(5)", "abs()", "abs(1, 2)", "abs(1,)", "min(1,)", "min(1 2)", "abs(-big)", "abs(0)",
                    "min(1 / 0, 2)", "max(0 and 1 / 0, 4)", "min(a ? 1 : 2, 3)", "foo(1)", "c.d(1)", "a(1)", "min.x(1)", "min", "max + 1", "abs", "min(abs(-2), max(1, 3))", "min(a, nope)",
                    "and", "or", "not", "1 and", "1 or", "and 1", "or 1", "a.and", "a.or.not", "x and y", "1 +", "+", "-", "()", "(1", "1)", "((1))", "(((2 + 3) * 4))", "2 * (3 + 4)", "1 + 2 * 3", "(1 + 2) * 3",
                    "10 - 2 - 3", "100 / 10 / 5", "100 / 10 * 5", "2 * 3 % 4", "7 % 4 * 2", "1 - -1", "1 + + 1", "1 - - - 1", "1,2", "1 2", "1 a", "a 1", "a b", "()1",
                    "12ab", "007", "00", "0", "1_000", "1e5", "0x10", "٣", "1٣", "a٣", "$a", "a$", "a-b", "a+b", "a*b", "a/b", "a%b", "a**b", "a ** b", "a<b", "a>b", "a <> b", "a = b", "a ! b", "a !b", "a != b",
                    "a ==b", "a=== b", "a <= b", "a =< b", "a >= b", "a => b", "a & b", "a | b", "a && b", "a || b", "a ^ b", "~a", "!a", "a ? b", "a ?? b", "a ?: b", "a # b", "a; b", "a\n+ 1", "1 +\n2", "1\t+\t2",
                    "1 +\r2", "1\u00a0+ 2", "1 + 2 ", " 1 + 2", "", " ", "\t", "   \t  1  ", "(" * 5 + "1" + ")" * 5, "(" * 5 + "1" + ")" * 4, "1 " + "+ 1 " * 100, "1" + "+1" * 249, "1" + "+1" * 250, "1" + "+1" * 249 + " ",
                    "1" + "+1" * 249 + "  ", "x" * 501, "0" * 501, "1 " * 251]]
    out += [e("a ? b : c.d", {"a": 1, "b": 2, "c": {"d": 3}}), e("a ? b : c.d", {"a": 0, "b": 2, "c": {"d": 3}}), e("a", {"a": 10 ** 18}), e("a", {"a": 10 ** 18 + 1}), e("a", {"a": -10 ** 18}),
            e("a", {"a": -10 ** 18 - 1}), e("a + 1", {"a": 10 ** 18}), e("a - 1", {"a": -10 ** 18}), e("a", {"a": True}), e("a", {"a": False}), e("a", {"a": 1.5}), e("a", {"a": None}), e("a", {"a": "1"}),
            e("a", {"a": [1]}), e("a.b", {"a": 5}), e("a.b", {"a": [1]}), e("a.b", {"a": {"b": True}}), e("a.b", {"a": {"b": {"c": 1}}}), e("a.b.c", {"a": {"b": {"c": 1}}}), e("a.b.c", {"a": {"b": 1}}),
            e("0 and a", {}), e("a or 1", {}), e("a", {}), e("1", {}), e("1", []), e("1", None), e("1", "x"), [1, {}], [None, {}], [["1"], {}], [1.5, {}],
            e("min(a, b)", {"a": 1}), e("a b", {"a": 1, "b": 2}), e("1 + 1", {"1": 5}), e("a", {"a": 3, "b": "x"}), e("t and 1", {"t": True}), e("0 and t", {"t": True}), e("1 or t", {"t": True}),
            e("t ? 1 : 2", {"t": True}), e("0 ? t : 2", {"t": True})]
    return out


EDGE = {"wa_chunk": _wa_edge(), "refund_alloc": _refund_edge(), "expr_eval": _expr_edge()}


def hidden_inputs(fn, n_random=150, seed=20261202):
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


def extra_inputs(fn, n=50, seed=778):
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
