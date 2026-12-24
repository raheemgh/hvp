"""Mutation check for the BOLTANE-HARD2 hidden suites. Each mutant is reference.py with ONE realistic bug injected (a source patch). The hidden suite of
its function must disagree with the reference on at least one input, otherwise the suite has no teeth against that bug. Test-support file."""
import os

_HERE = os.path.dirname(os.path.abspath(__file__))
_SRC = open(os.path.join(_HERE, "reference.py"), encoding="utf-8").read()

# (function under test, mutant name, old snippet, new snippet)  -- the snippet must occur exactly once in reference.py
PATCHES = [
    ("wa_chunk", "kind_order_swapped", "for kind in (1, 2, 3):", "for kind in (2, 1, 3):"),
    ("wa_chunk", "kind_order_reversed", "for kind in (1, 2, 3):", "for kind in (3, 2, 1):"),
    ("wa_chunk", "smallest_position", "p = max(cand)", "p = min(cand)"),
    ("wa_chunk", "suffix_without_space", 'suffix = f" ({i}/{n})"', 'suffix = f"({i}/{n})"'),
    ("wa_chunk", "piece_not_rstripped", "out.append(rest[:p].rstrip() + suffix)", "out.append(rest[:p] + suffix)"),
    ("wa_chunk", "last_piece_not_rstripped", "out.append(rest.rstrip() + suffix)", "out.append(rest + suffix)"),
    ("wa_chunk", "rest_not_lstripped_after_cut", "rest = rest[p:].lstrip()", "rest = rest[p:]"),
    ("wa_chunk", "text_not_lstripped_at_start", "rest = text.lstrip()", "rest = text"),
    ("wa_chunk", "room_one_short", "room = limit - len(suffix)", "room = limit - len(suffix) - 1"),
    ("wa_chunk", "tab_is_a_break", 'return rest[q - 1] == " "', 'return rest[q - 1] in " \\t"'),
    ("wa_chunk", "short_text_rule_strict", "if len(text) <= limit:", "if len(text) < limit:"),
    ("wa_chunk", "part_count_may_be_one", "for n in range(2, 10000):", "for n in range(1, 10000):"),
    ("wa_chunk", "whitespace_only_text_accepted", 'text.strip() == ""', 'text == ""'),
    ("wa_chunk", "limit_upper_exclusive", "20 <= limit <= 4096", "20 <= limit < 4096"),
    ("wa_chunk", "limit_lower_21", "20 <= limit <= 4096", "21 <= limit <= 4096"),
    ("wa_chunk", "text_cap_20001", "len(text) > 20000", "len(text) > 20001"),
    ("wa_chunk", "blank_line_cut_before_newlines", 'return q >= 2 and rest[q - 2:q] == "\\n\\n"', 'return q >= 2 and rest[q - 1:q + 1] == "\\n\\n"'),
    ("refund_alloc", "pct_floor", "total_disc = (subtotal * discount[1] + 5000) // 10000", "total_disc = subtotal * discount[1] // 10000"),
    ("refund_alloc", "remainder_ties_to_higher_index", "key=lambda k: (-rem[k], k))[:left]", "key=lambda k: (-rem[k], -k))[:left]"),
    ("refund_alloc", "remainders_to_first_lines", "for i in sorted(range(len(parsed)), key=lambda k: (-rem[k], k))[:left]:", "for i in range(left):"),
    ("refund_alloc", "tax_floor", "tax = [(n * p[3] + 5000) // 10000 for n, p in zip(net, parsed)]", "tax = [n * p[3] // 10000 for n, p in zip(net, parsed)]"),
    ("refund_alloc", "tax_on_gross", "tax = [(n * p[3] + 5000) // 10000 for n, p in zip(net, parsed)]", "tax = [(g * p[3] + 5000) // 10000 for g, p in zip(gross, parsed)]"),
    ("refund_alloc", "extra_cents_on_first_units", "return k * base + max(0, k - (qty - extra))", "return k * base + min(k, extra)"),
    ("refund_alloc", "refund_is_proportional_floor", "return k * base + max(0, k - (qty - extra))", "return amount * k // qty"),
    ("refund_alloc", "fixed_discount_above_subtotal_ok", "if discount[1] > subtotal:", "if False:"),
    ("refund_alloc", "duplicate_refund_sku_ok", "rf[0] not in by_sku or rf[0] in seen:", "rf[0] not in by_sku:"),
    ("refund_alloc", "refund_quantity_unbounded", "not 1 <= rf[1] <= parsed[by_sku[rf[0]]][1]:", "not 1 <= rf[1]:"),
    ("refund_alloc", "refund_rows_sorted_by_line", "for sku, k in refunds:", "for sku, k in sorted(refunds, key=lambda r: by_sku[r[0]]):"),
    ("refund_alloc", "tax_bp_limit_10000", "0 <= tax <= 5000", "0 <= tax <= 10000"),
    ("refund_alloc", "thirty_one_lines_ok", "not 1 <= len(lines) <= 30", "not 1 <= len(lines) <= 31"),
    ("refund_alloc", "bool_qty_accepted", "def _is_int(x):\n    return type(x) is int", "def _is_int(x):\n    return isinstance(x, int)"),
    ("refund_alloc", "pct_bp_limit_10001", "0 <= discount[1] <= 10000:", "0 <= discount[1] <= 10001:"),
    ("refund_alloc", "refund_total_only_net", 'return {"order_total": sum(net) + sum(tax), "refund": rows, "refund_total": rn + rt}', 'return {"order_total": sum(net) + sum(tax), "refund": rows, "refund_total": rn}'),
    ("refund_alloc", "order_total_without_tax", 'return {"order_total": sum(net) + sum(tax),', 'return {"order_total": sum(net),'),
    ("refund_alloc", "zero_price_line_gets_share", "rem = [total_disc * g % subtotal for g in gross]", "rem = [total_disc * g % subtotal + (1 if g == 0 else 0) for g in gross]"),
    ("expr_eval", "division_floors", "    q = abs(a) // abs(b)\n    return -q if (a < 0) != (b < 0) else q", "    return a // b"),
    ("expr_eval", "mod_sign_of_divisor", "return _chk(a - b * _tdiv(a, b))", "return _chk(a % b)"),
    ("expr_eval", "unary_minus_binds_tighter_than_power", 'return ("neg" if op == "-" else "pos", self.unary())', 'return ("neg" if op == "-" else "pos", self.primary())'),
    ("expr_eval", "power_exponent_is_primary", 'return ("**", n, self.unary())', 'return ("**", n, self.primary())'),
    ("expr_eval", "and_evaluates_both", "return 1 if (_eval(n[1], env) != 0 and _eval(n[2], env) != 0) else 0", "return 1 if all([_eval(n[1], env) != 0, _eval(n[2], env) != 0]) else 0"),
    ("expr_eval", "or_evaluates_both", "return 1 if (_eval(n[1], env) != 0 or _eval(n[2], env) != 0) else 0", "return 1 if any([_eval(n[1], env) != 0, _eval(n[2], env) != 0]) else 0"),
    ("expr_eval", "ternary_evaluates_both", "return _eval(n[2], env) if _eval(n[1], env) != 0 else _eval(n[3], env)", "return [_eval(n[3], env), _eval(n[2], env)][_eval(n[1], env) != 0]"),
    ("expr_eval", "comparison_chain_allowed", '            if self.peek() in _CMP:\n                raise ValueError("chained comparison")', "            while self.peek() in _CMP:\n                n = (self.take()[0], n, self.add())"),
    ("expr_eval", "leading_zero_accepted", 'if (len(lit) > 1 and lit[0] == "0") or (j < len(s)', "if (j < len(s)"),
    ("expr_eval", "literal_limit_times_ten", " or int(lit) > _LIMIT:", " or int(lit) > _LIMIT * 10:"),
    ("expr_eval", "multiplication_not_checked", "return _chk(a * b)", "return a * b"),
    ("expr_eval", "addition_not_checked", "return _chk(a + b)", "return a + b"),
    ("expr_eval", "negative_exponent_allowed", "if b < 0 or (abs(a) > 1 and b > 62):", "if (abs(a) > 1 and b > 62):"),
    ("expr_eval", "bool_variable_accepted", "if not _is_int(cur) or abs(cur) > _LIMIT:", "if not isinstance(cur, int) or abs(cur) > _LIMIT:"),
    ("expr_eval", "path_through_non_dict", "if not isinstance(cur, dict) or seg not in cur:", "if isinstance(cur, dict) and seg not in cur:"),
    ("expr_eval", "abs_accepts_many_arguments", '(segs[0] == "abs" and len(args) != 1) or not args', "not args"),
    ("expr_eval", "or_returns_operand", "return 1 if (_eval(n[1], env) != 0 or _eval(n[2], env) != 0) else 0", "return _eval(n[1], env) or _eval(n[2], env)"),
    ("expr_eval", "ternary_else_not_right_associative", "            b = self.ternary()\n            return", "            b = self.or_()\n            return"),
    ("expr_eval", "newline_is_whitespace", 'if ch in " \\t":', 'if ch in " \\t\\n":'),
    ("expr_eval", "variable_limit_ignored", "if not _is_int(cur) or abs(cur) > _LIMIT:", "if not _is_int(cur):"),
    ("expr_eval", "not_binds_tighter_than_comparison", "            return (\"not\", self.not_())\n        return self.cmp()", "            return (\"not\", self.cmp())\n        return self.cmp()"),
    ("expr_eval", "expr_length_501", "len(expr) > 500", "len(expr) > 501"),
    ("expr_eval", "trailing_tokens_ignored", '    if p.i != len(p.t):\n        raise ValueError("trailing tokens")', "    pass"),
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
