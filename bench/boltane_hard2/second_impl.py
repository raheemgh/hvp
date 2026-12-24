"""BOLTANE-HARD2 second implementation, written from the spec text with a different structure than reference.py (Fractions, explicit per-unit
lists, a Pratt parser with thunks). Test-support file. The two must agree on every input, otherwise the spec is ambiguous or one of them is wrong."""
import re
from fractions import Fraction


def _isint(x):
    return isinstance(x, int) and not isinstance(x, bool)


# ------------------------------------------------------------------ wa_chunk
def _cut(rest, room):
    """index of the cut for a rest longer than room, as the spec orders the three kinds of break"""
    window = rest[:room]
    p2 = window.rfind("\n\n")
    if p2 != -1 and p2 + 2 >= 2:
        return p2 + 2
    p1 = window.rfind("\n")
    if p1 != -1:
        return p1 + 1
    p0 = window.rfind(" ")
    if p0 != -1:
        return p0 + 1
    return room


def _try(text, limit, n):
    parts, rest, i = [], text.lstrip(), 0
    while len(rest) > 0:
        i += 1
        if i > n:
            return None
        tail = " (" + str(i) + "/" + str(n) + ")"
        room = limit - len(tail)
        if room < 1:
            return None
        if len(rest) <= room:
            parts.append(rest.rstrip() + tail)
            rest = ""
        else:
            c = _cut(rest, room)
            parts.append(rest[:c].rstrip() + tail)
            rest = rest[c:].lstrip()
    return parts if len(parts) == n else None


def wa_chunk(text, limit):
    if type(text) is not str or not text.strip() or len(text) > 20000:
        raise ValueError
    if type(limit) is not int or limit < 20 or limit > 4096:
        raise ValueError
    if len(text) <= limit:
        return [text]
    n = 2
    while n <= 9999:
        r = _try(text, limit, n)
        if r:
            return r
        n += 1
    raise ValueError


# ------------------------------------------------------------------ refund_alloc
def refund_alloc(lines, discount, refunds):
    if type(lines) is not list or len(lines) < 1 or len(lines) > 30:
        raise ValueError
    names = []
    for ln in lines:
        if type(ln) is not list or len(ln) != 4:
            raise ValueError
        s, q, p, t = ln
        if type(s) is not str or not s or s in names:
            raise ValueError
        if not all(_isint(v) for v in (q, p, t)) or not (1 <= q <= 1000) or not (0 <= p <= 10 ** 7) or not (0 <= t <= 5000):
            raise ValueError
        names.append(s)
    qty = [ln[1] for ln in lines]
    gross = [ln[1] * ln[2] for ln in lines]
    subtotal = sum(gross)
    if discount is None:
        disc = 0
    elif type(discount) is list and len(discount) == 2 and discount[0] == "pct" and _isint(discount[1]) and discount[1] in range(0, 10001):
        disc = int((Fraction(subtotal * discount[1], 10000) + Fraction(1, 2)) // 1)  # floor(x + 1/2)
    elif type(discount) is list and len(discount) == 2 and discount[0] == "fixed" and _isint(discount[1]) and discount[1] >= 0:
        disc = discount[1]
        if disc > subtotal:
            raise ValueError
    else:
        raise ValueError
    if type(refunds) is not list:
        raise ValueError
    used = []
    for r in refunds:
        if type(r) is not list or len(r) != 2 or type(r[0]) is not str or r[0] not in names or r[0] in used:
            raise ValueError
        if not _isint(r[1]) or r[1] < 1 or r[1] > qty[names.index(r[0])]:
            raise ValueError
        used.append(r[0])
    shares = [Fraction(0)] * len(lines)
    if subtotal:
        shares = [Fraction(disc * g, subtotal) for g in gross]
    floors = [int(f // 1) for f in shares]
    missing = disc - sum(floors) if subtotal else 0
    order = sorted(range(len(lines)), key=lambda i: (-(shares[i] - floors[i]), i))
    for i in order[:missing]:
        floors[i] += 1
    nets = [gross[i] - floors[i] for i in range(len(lines))]
    taxes = []
    for i in range(len(lines)):
        x = Fraction(nets[i] * lines[i][3], 10000)
        taxes.append(int((x + Fraction(1, 2)) // 1))

    def units(total, q):
        base, extra = total // q, total % q
        return [base] * (q - extra) + [base + 1] * extra  # unit 1 first; the last `extra` units carry one more

    out, rn, rt = [], 0, 0
    for sku, k in refunds:
        i = names.index(sku)
        a, b = sum(units(nets[i], qty[i])[:k]), sum(units(taxes[i], qty[i])[:k])
        out.append([sku, a, b])
        rn, rt = rn + a, rt + b
    return {"order_total": sum(nets) + sum(taxes), "refund": out, "refund_total": rn + rt}


# ------------------------------------------------------------------ expr_eval
BIG = 10 ** 18


def _lex(src):
    pos, toks = 0, []
    pat = re.compile(r"[ \t]+|(?P<num>[0-9]+)|(?P<id>[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)*)|(?P<op>\*\*|==|!=|<=|>=|[<>+\-*/%(),?:])")
    while pos < len(src):
        m = pat.match(src, pos)
        if not m:
            raise ValueError
        pos = m.end()
        if m.group("num") is not None:
            d = m.group("num")
            if not d.isascii() or (len(d) > 1 and d[0] == "0") or int(d) > BIG:
                raise ValueError
            if pos < len(src) and (src[pos].isalpha() or src[pos] == "_") and src[pos].isascii():
                raise ValueError
            toks.append(("n", int(d)))
        elif m.group("id") is not None:
            w = m.group("id")
            toks.append(("k", w) if w in ("and", "or", "not") else ("v", w.split(".")))
        elif m.group("op") is not None:
            toks.append(("o", m.group("op")))
    return toks


def _guard(v):
    if v > BIG or v < -BIG:
        raise ValueError
    return v


def _trunc_div(a, b):
    if b == 0:
        raise ValueError
    q = abs(a) // abs(b)
    return q if (a >= 0) == (b >= 0) else -q


class _Pratt:
    # binding powers: ternary 1, or 2, and 3, not (prefix) 4, comparison 5, additive 6, multiplicative 7, unary 8, power 9
    def __init__(self, toks):
        self.toks, self.pos = toks, 0

    def cur(self):
        return self.toks[self.pos] if self.pos < len(self.toks) else ("end", None)

    def adv(self):
        t = self.cur()
        self.pos += 1
        return t

    def want(self, val):
        t = self.adv()
        if t[1] != val or t[0] not in ("o", "k"):
            raise ValueError

    def expr(self, rbp=0):
        left = self.nud(rbp)
        while True:
            t = self.cur()
            if t[0] == "o" and t[1] == "?" and rbp < 1:
                self.adv()
                a = self.expr(0)
                self.want(":")
                b = self.expr(0)
                left = self._tern(left, a, b)
                continue
            lbp = {"or": 2, "and": 3}.get(t[1]) if t[0] == "k" else {"==": 5, "!=": 5, "<": 5, "<=": 5, ">": 5, ">=": 5, "+": 6, "-": 6, "*": 7, "/": 7, "%": 7}.get(t[1]) if t[0] == "o" else None
            if lbp is None or lbp <= rbp:
                break
            self.adv()
            if lbp == 5:
                right = self.expr(5)
                nxt = self.cur()
                if nxt[0] == "o" and nxt[1] in ("==", "!=", "<", "<=", ">", ">="):
                    raise ValueError
                left = self._bin(t[1], left, right)
            elif lbp in (2, 3):
                left = self._logic(t[1], left, self.expr(lbp))
            else:
                left = self._bin(t[1], left, self.expr(lbp))
        return left

    def nud(self, rbp=0):
        t = self.adv()
        if t[0] == "n":
            v = t[1]
            return self._pow_tail(lambda env, v=v: v)
        if t[0] == "k" and t[1] == "not":
            if rbp > 3:
                raise ValueError
            inner = self.expr(3)
            return lambda env: 1 if inner(env) == 0 else 0
        if t[0] == "o" and t[1] in ("-", "+"):
            inner = self.expr(8) if True else None
            return (lambda env: _guard(-inner(env))) if t[1] == "-" else inner
        if t[0] == "o" and t[1] == "(":
            inner = self.expr(0)
            self.want(")")
            return self._pow_tail(inner)
        if t[0] == "v":
            if self.cur() == ("o", "("):
                if len(t[1]) != 1 or t[1][0] not in ("min", "max", "abs"):
                    raise ValueError
                self.adv()
                args = []
                if self.cur() != ("o", ")"):
                    args.append(self.expr(0))
                    while self.cur() == ("o", ","):
                        self.adv()
                        args.append(self.expr(0))
                self.want(")")
                if not args or (t[1][0] == "abs" and len(args) != 1):
                    raise ValueError
                fn = {"min": lambda *v: min(v), "max": lambda *v: max(v), "abs": lambda x: abs(x)}[t[1][0]]
                return self._pow_tail(lambda env: fn(*[a(env) for a in args]))
            path = t[1]

            def look(env, path=path):
                cur = env
                for seg in path:
                    if type(cur) is not dict or seg not in cur:
                        raise ValueError
                    cur = cur[seg]
                if type(cur) is not int or abs(cur) > BIG:
                    raise ValueError
                return cur
            return self._pow_tail(look)
        raise ValueError

    def _pow_tail(self, base):
        if self.cur() == ("o", "**"):
            self.adv()
            exp = self.expr(8)  # exponent is a unary-level expression, so 2 ** -1 parses and 2 ** 3 ** 2 groups to the right

            def pw(env):
                b, e = base(env), exp(env)
                if e < 0 or (abs(b) > 1 and e > 62):
                    raise ValueError
                return _guard(b ** e)
            return pw
        return base

    @staticmethod
    def _tern(c, a, b):
        return lambda env: a(env) if c(env) != 0 else b(env)

    @staticmethod
    def _logic(op, lf, rt):
        if op == "or":
            return lambda env: 1 if lf(env) != 0 else (1 if rt(env) != 0 else 0)
        return lambda env: 0 if lf(env) == 0 else (1 if rt(env) != 0 else 0)

    @staticmethod
    def _bin(op, lf, rt):
        def run(env):
            a = lf(env)
            b = rt(env)
            if op == "+":
                return _guard(a + b)
            if op == "-":
                return _guard(a - b)
            if op == "*":
                return _guard(a * b)
            if op == "/":
                return _guard(_trunc_div(a, b))
            if op == "%":
                return _guard(a - b * _trunc_div(a, b))
            return 1 if {"==": a == b, "!=": a != b, "<": a < b, "<=": a <= b, ">": a > b, ">=": a >= b}[op] else 0
        return run


def expr_eval(expr, vars):
    if type(expr) is not str or len(expr) > 500 or type(vars) is not dict:
        raise ValueError
    p = _Pratt(_lex(expr))
    fn = p.expr(0)
    if p.pos != len(p.toks):
        raise ValueError
    return fn(vars)


ALL = {"wa_chunk": wa_chunk, "refund_alloc": refund_alloc, "expr_eval": expr_eval}
