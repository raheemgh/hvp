"""BOLTANE-HARD2 reference implementations (the truth behind the hidden suites). Test-support file: models never see it."""
import re


def _is_int(x):
    return type(x) is int


# --------------------------------------------------------------------------------------------------------------------------------------------
# wa_chunk
# --------------------------------------------------------------------------------------------------------------------------------------------
def _is_break(rest, q, kind):
    if kind == 1:
        return q >= 2 and rest[q - 2:q] == "\n\n"
    if kind == 2:
        return rest[q - 1] == "\n"
    return rest[q - 1] == " "


def _pieces_for(text, limit, n):
    out = []
    rest = text.lstrip()
    i = 0
    while rest:
        i += 1
        if i > n:
            return None
        suffix = f" ({i}/{n})"
        room = limit - len(suffix)
        if room < 1:
            return None
        if len(rest) <= room:
            out.append(rest.rstrip() + suffix)
            break
        p = None
        for kind in (1, 2, 3):
            cand = [q for q in range(1, room + 1) if _is_break(rest, q, kind)]
            if cand:
                p = max(cand)
                break
        if p is None:
            p = room
        out.append(rest[:p].rstrip() + suffix)
        rest = rest[p:].lstrip()
    return out if len(out) == n else None


def wa_chunk(text, limit):
    if not isinstance(text, str) or text.strip() == "" or len(text) > 20000:
        raise ValueError("text")
    if not _is_int(limit) or not 20 <= limit <= 4096:
        raise ValueError("limit")
    if len(text) <= limit:
        return [text]
    for n in range(2, 10000):
        got = _pieces_for(text, limit, n)
        if got is not None:
            return got
    raise ValueError("no consistent number of parts")


# --------------------------------------------------------------------------------------------------------------------------------------------
# refund_alloc
# --------------------------------------------------------------------------------------------------------------------------------------------
def _unit_sum(amount, qty, k):
    base, extra = divmod(amount, qty)
    return k * base + max(0, k - (qty - extra))


def refund_alloc(lines, discount, refunds):
    if not isinstance(lines, list) or not 1 <= len(lines) <= 30:
        raise ValueError("lines")
    skus, parsed = set(), []
    for ln in lines:
        if not isinstance(ln, list) or len(ln) != 4:
            raise ValueError("line")
        sku, qty, price, tax = ln
        if not isinstance(sku, str) or sku == "" or sku in skus:
            raise ValueError("sku")
        if not (_is_int(qty) and 1 <= qty <= 1000 and _is_int(price) and 0 <= price <= 10_000_000 and _is_int(tax) and 0 <= tax <= 5000):
            raise ValueError("line values")
        skus.add(sku)
        parsed.append((sku, qty, price, tax))
    gross = [q * p for _, q, p, _ in parsed]
    subtotal = sum(gross)
    if discount is None:
        total_disc = 0
    elif isinstance(discount, list) and len(discount) == 2 and discount[0] == "pct" and _is_int(discount[1]) and 0 <= discount[1] <= 10000:
        total_disc = (subtotal * discount[1] + 5000) // 10000
    elif isinstance(discount, list) and len(discount) == 2 and discount[0] == "fixed" and _is_int(discount[1]) and discount[1] >= 0:
        if discount[1] > subtotal:
            raise ValueError("discount larger than the subtotal")
        total_disc = discount[1]
    else:
        raise ValueError("discount")
    if not isinstance(refunds, list):
        raise ValueError("refunds")
    by_sku = {p[0]: i for i, p in enumerate(parsed)}
    seen = set()
    for rf in refunds:
        if not isinstance(rf, list) or len(rf) != 2 or not isinstance(rf[0], str) or rf[0] not in by_sku or rf[0] in seen:
            raise ValueError("refund")
        if not _is_int(rf[1]) or not 1 <= rf[1] <= parsed[by_sku[rf[0]]][1]:
            raise ValueError("refund quantity")
        seen.add(rf[0])
    alloc = [0] * len(parsed)
    if subtotal > 0 and total_disc > 0:
        base = [total_disc * g // subtotal for g in gross]
        rem = [total_disc * g % subtotal for g in gross]
        left = total_disc - sum(base)
        for i in sorted(range(len(parsed)), key=lambda k: (-rem[k], k))[:left]:
            base[i] += 1
        alloc = base
    net = [g - a for g, a in zip(gross, alloc)]  # noqa: B905
    tax = [(n * p[3] + 5000) // 10000 for n, p in zip(net, parsed)]  # noqa: B905
    rows, rn, rt = [], 0, 0
    for sku, k in refunds:
        i = by_sku[sku]
        a, b = _unit_sum(net[i], parsed[i][1], k), _unit_sum(tax[i], parsed[i][1], k)
        rows.append([sku, a, b])
        rn += a
        rt += b
    return {"order_total": sum(net) + sum(tax), "refund": rows, "refund_total": rn + rt}


# --------------------------------------------------------------------------------------------------------------------------------------------
# expr_eval
# --------------------------------------------------------------------------------------------------------------------------------------------
_LIMIT = 10 ** 18
_OPS = ("**", "==", "!=", "<=", ">=", "<", ">", "+", "-", "*", "/", "%", "(", ")", ",", "?", ":")
_CMP = ("==", "!=", "<", "<=", ">", ">=")
_SEG = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


def _tokens(s):
    out, i = [], 0
    while i < len(s):
        ch = s[i]
        if ch in " \t":
            i += 1
        elif "0" <= ch <= "9" and ch.isascii():
            j = i
            while j < len(s) and s[j].isascii() and s[j].isdigit():
                j += 1
            lit = s[i:j]
            if (len(lit) > 1 and lit[0] == "0") or (j < len(s) and (s[j].isascii() and (s[j].isalpha() or s[j] == "_"))) or int(lit) > _LIMIT:
                raise ValueError("number")
            out.append(("num", int(lit)))
            i = j
        elif ch.isascii() and (ch.isalpha() or ch == "_"):
            m = _SEG.match(s, i)
            j = m.end()
            segs = [m.group()]
            while j < len(s) and s[j] == ".":
                m2 = _SEG.match(s, j + 1)
                if not m2:
                    raise ValueError("path")
                segs.append(m2.group())
                j = m2.end()
            if len(segs) == 1 and segs[0] in ("and", "or", "not"):
                out.append((segs[0], None))
            else:
                out.append(("path", segs))
            i = j
        else:
            for op in _OPS:
                if s.startswith(op, i):
                    out.append((op, None))
                    i += len(op)
                    break
            else:
                raise ValueError("character")
    return out


class _P:
    def __init__(self, toks):
        self.t, self.i = toks, 0

    def peek(self):
        return self.t[self.i][0] if self.i < len(self.t) else None

    def take(self, kind=None):
        if self.i >= len(self.t) or (kind is not None and self.t[self.i][0] != kind):
            raise ValueError("syntax")
        self.i += 1
        return self.t[self.i - 1]

    def ternary(self):
        c = self.or_()
        if self.peek() == "?":
            self.take("?")
            a = self.ternary()
            self.take(":")
            b = self.ternary()
            return ("?", c, a, b)
        return c

    def or_(self):
        n = self.and_()
        while self.peek() == "or":
            self.take()
            n = ("or", n, self.and_())
        return n

    def and_(self):
        n = self.not_()
        while self.peek() == "and":
            self.take()
            n = ("and", n, self.not_())
        return n

    def not_(self):
        if self.peek() == "not":
            self.take()
            return ("not", self.not_())
        return self.cmp()

    def cmp(self):
        n = self.add()
        if self.peek() in _CMP:
            op = self.take()[0]
            n = (op, n, self.add())
            if self.peek() in _CMP:
                raise ValueError("chained comparison")
        return n

    def add(self):
        n = self.mul()
        while self.peek() in ("+", "-"):
            op = self.take()[0]
            n = (op, n, self.mul())
        return n

    def mul(self):
        n = self.unary()
        while self.peek() in ("*", "/", "%"):
            op = self.take()[0]
            n = (op, n, self.unary())
        return n

    def unary(self):
        if self.peek() in ("-", "+"):
            op = self.take()[0]
            return ("neg" if op == "-" else "pos", self.unary())
        return self.pow()

    def pow(self):
        n = self.primary()
        if self.peek() == "**":
            self.take()
            return ("**", n, self.unary())
        return n

    def primary(self):
        k = self.peek()
        if k == "num":
            return ("num", self.take()[1])
        if k == "(":
            self.take()
            n = self.ternary()
            self.take(")")
            return n
        if k == "path":
            segs = self.take()[1]
            if self.peek() == "(":
                if len(segs) != 1 or segs[0] not in ("min", "max", "abs"):
                    raise ValueError("function")
                self.take("(")
                args = []
                if self.peek() != ")":
                    args.append(self.ternary())
                    while self.peek() == ",":
                        self.take()
                        args.append(self.ternary())
                self.take(")")
                if (segs[0] == "abs" and len(args) != 1) or not args:
                    raise ValueError("arity")
                return ("call", segs[0], args)
            return ("var", segs)
        raise ValueError("syntax")


def _chk(v):
    if abs(v) > _LIMIT:
        raise ValueError("overflow")
    return v


def _tdiv(a, b):
    if b == 0:
        raise ValueError("division by zero")
    q = abs(a) // abs(b)
    return -q if (a < 0) != (b < 0) else q


def _eval(n, env):
    k = n[0]
    if k == "num":
        return n[1]
    if k == "var":
        cur = env
        for seg in n[1]:
            if not isinstance(cur, dict) or seg not in cur:
                raise ValueError("unknown variable")
            cur = cur[seg]
        if not _is_int(cur) or abs(cur) > _LIMIT:
            raise ValueError("variable value")
        return cur
    if k == "?":
        return _eval(n[2], env) if _eval(n[1], env) != 0 else _eval(n[3], env)
    if k == "or":
        return 1 if (_eval(n[1], env) != 0 or _eval(n[2], env) != 0) else 0
    if k == "and":
        return 1 if (_eval(n[1], env) != 0 and _eval(n[2], env) != 0) else 0
    if k == "not":
        return 1 if _eval(n[1], env) == 0 else 0
    if k in _CMP:
        a, b = _eval(n[1], env), _eval(n[2], env)
        return 1 if {"==": a == b, "!=": a != b, "<": a < b, "<=": a <= b, ">": a > b, ">=": a >= b}[k] else 0
    if k == "neg":
        return _chk(-_eval(n[1], env))
    if k == "pos":
        return _eval(n[1], env)
    if k == "call":
        vals = [_eval(a, env) for a in n[2]]
        return {"min": lambda *v: min(v), "max": lambda *v: max(v), "abs": lambda *v: abs(v[0])}[n[1]](*vals)  # min(v): Python's min(1) with one int raises TypeError
    a, b = _eval(n[1], env), _eval(n[2], env)
    if k == "+":
        return _chk(a + b)
    if k == "-":
        return _chk(a - b)
    if k == "*":
        return _chk(a * b)
    if k == "/":
        return _chk(_tdiv(a, b))
    if k == "%":
        return _chk(a - b * _tdiv(a, b))
    if b < 0 or (abs(a) > 1 and b > 62):
        raise ValueError("exponent")
    return _chk(a ** b)


def expr_eval(expr, vars):
    if not isinstance(expr, str) or len(expr) > 500 or not isinstance(vars, dict):
        raise ValueError("arguments")
    p = _P(_tokens(expr))
    tree = p.ternary()
    if p.i != len(p.t):
        raise ValueError("trailing tokens")
    return _eval(tree, vars)


ALL = {"wa_chunk": wa_chunk, "refund_alloc": refund_alloc, "expr_eval": expr_eval}
