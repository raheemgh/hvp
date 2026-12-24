export interface Rat {
  readonly num: bigint;
  readonly den: bigint;
}

function abs(n: bigint): bigint { return n < 0n ? -n : n; }
function gcd(a: bigint, b: bigint): bigint {
  a = abs(a); b = abs(b);
  while (b !== 0n) { const t = a % b; a = b; b = t; }
  return a;
}
export function rat(num: bigint, den: bigint = 1n): Rat {
  if (den === 0n) throw new Error("zero denominator");
  if (den < 0n) { num = -num; den = -den; }
  if (num === 0n) return { num: 0n, den: 1n };
  const g = gcd(num, den);
  return { num: num / g, den: den / g };
}
const R0 = rat(0n), R1 = rat(1n), RN1 = rat(-1n);
function add(a: Rat, b: Rat): Rat { return rat(a.num * b.den + b.num * a.den, a.den * b.den); }
function neg(a: Rat): Rat { return rat(-a.num, a.den); }
function sub(a: Rat, b: Rat): Rat { return add(a, neg(b)); }
function mul(a: Rat, b: Rat): Rat { return rat(a.num * b.num, a.den * b.den); }
function div(a: Rat, b: Rat): Rat {
  if (b.num === 0n) throw new Error("division by zero");
  return rat(a.num * b.den, a.den * b.num);
}
function cmp(a: Rat, b: Rat): number {
  const n = a.num * b.den - b.num * a.den;
  return n < 0n ? -1 : n > 0n ? 1 : 0;
}
function floorRat(a: Rat): bigint {
  let q = a.num / a.den;
  if (a.num < 0n && a.num % a.den !== 0n) q--;
  return q;
}
function ceilRat(a: Rat): bigint { return -floorRat(neg(a)); }
function ratKey(a: Rat): string { return a.den === 1n ? `${a.num}` : `${a.num}/${a.den}`; }

export type Sort = 'int' | 'real';
export type Term =
  | { kind: 'const'; value: Rat }
  | { kind: 'var'; name: string; sort: Sort }
  | { kind: 'add'; args: Term[] }
  | { kind: 'sub'; left: Term; right: Term }
  | { kind: 'neg'; arg: Term }
  | { kind: 'scale'; k: Rat; arg: Term }
  | { kind: 'div_k'; arg: Term; d: bigint }
  | { kind: 'mod_k'; arg: Term; d: bigint }
  | { kind: 'to_int'; arg: Term }
  | { kind: 'app'; fn: string; args: Term[] }
  | { kind: 'ite'; cond: Formula; then: Term; else: Term };

export type Formula =
  | { kind: 'bool'; value: boolean }
  | { kind: 'bvar'; name: string }
  | { kind: 'not'; arg: Formula }
  | { kind: 'and'; args: Formula[] }
  | { kind: 'or'; args: Formula[] }
  | { kind: 'implies'; left: Formula; right: Formula }
  | { kind: 'iff'; left: Formula; right: Formula }
  | { kind: 'is_int'; arg: Term }
  | { kind: 'cmp'; op: '=' | '!=' | '<' | '<=' | '>' | '>='; left: Term; right: Term }
  | { kind: 'b_ite'; cond: Formula; then: Formula; else: Formula };

export interface Model {
  bools: Record<string, boolean>;
  nums: Record<string, Rat>;
  fns: Record<string, Rat>;
}
export interface FarkasCert { multipliers: Record<string, Rat>; }
export type CheckResult =
  | { status: 'sat'; model: Model }
  | { status: 'unsat'; core: string[]; farkas?: FarkasCert };

type Aff = { c: Rat; a: Map<string, Rat> };
type Constraint = { e: Aff; strict: boolean; cert: Map<string, Rat> };
type Lit =
  | { k: 'bool'; name: string; value: boolean }
  | { k: 'cmp'; op: '=' | '!=' | '<' | '<=' | '>' | '>='; left: Term; right: Term }
  | { k: 'int'; arg: Term; positive: boolean };
type AppRec = { fn: string; args: Aff[]; out: string; labels: Set<string> };
type State = {
  cs: Constraint[];
  rows: Aff[];
  ints: Set<string>;
  vars: Set<string>;
  apps: AppRec[];
  appCache: Map<string, string>;
  counter: number;
};
type Compiled = { state: State; bools: Map<string, boolean> };

function aff(c: Rat = R0, a: Map<string, Rat> = new Map()): Aff {
  const b = new Map<string, Rat>();
  for (const [k, v] of a) if (v.num !== 0n) b.set(k, v);
  return { c, a: b };
}
function affAdd(x: Aff, y: Aff): Aff {
  const a = new Map(x.a);
  for (const [k, v] of y.a) {
    const z = add(a.get(k) || R0, v);
    if (z.num === 0n) a.delete(k); else a.set(k, z);
  }
  return aff(add(x.c, y.c), a);
}
function affScale(k: Rat, x: Aff): Aff {
  const a = new Map<string, Rat>();
  for (const [v, n] of x.a) {
    const z = mul(k, n);
    if (z.num !== 0n) a.set(v, z);
  }
  return aff(mul(k, x.c), a);
}
function affSub(x: Aff, y: Aff): Aff { return affAdd(x, affScale(RN1, y)); }
function eqOp(op: string): string {
  return ({ '<': '>=', '<=': '>', '>': '<=', '>=': '<', '=': '!=', '!=': '=' } as Record<string, string>)[op];
}
function termKey(t: Term): string {
  switch (t.kind) {
    case 'const': return `c:${ratKey(t.value)}`;
    case 'var': return `v:${t.name}:${t.sort}`;
    case 'add': return `a(${t.args.map(termKey).join(';')})`;
    case 'sub': return `s(${termKey(t.left)};${termKey(t.right)})`;
    case 'neg': return `n(${termKey(t.arg)})`;
    case 'scale': return `k:${ratKey(t.k)}(${termKey(t.arg)})`;
    case 'div_k': return `d:${t.d}(${termKey(t.arg)})`;
    case 'mod_k': return `m:${t.d}(${termKey(t.arg)})`;
    case 'to_int': return `i(${termKey(t.arg)})`;
    case 'app': return `f:${t.fn}(${t.args.map(termKey).join(';')})`;
    case 'ite': return `ite(${formulaKey(t.cond)};${termKey(t.then)};${termKey(t.else)})`;
  }
}
function formulaKey(f: Formula): string {
  switch (f.kind) {
    case 'bool': return `${f.value}`;
    case 'bvar': return `b:${f.name}`;
    case 'not': return `!${formulaKey(f.arg)}`;
    case 'and': return `&(${f.args.map(formulaKey).join(';')})`;
    case 'or': return `|(${f.args.map(formulaKey).join(';')})`;
    case 'implies': return `->(${formulaKey(f.left)};${formulaKey(f.right)})`;
    case 'iff': return `<->(${formulaKey(f.left)};${formulaKey(f.right)})`;
    case 'is_int': return `int(${termKey(f.arg)})`;
    case 'cmp': return `cmp:${f.op}(${termKey(f.left)};${termKey(f.right)})`;
    case 'b_ite': return `bi(${formulaKey(f.cond)};${formulaKey(f.then)};${formulaKey(f.else)})`;
  }
}
type TV = { term: Term; conds: Formula[] };
function productTV(parts: TV[][], build: (ts: Term[]) => Term): TV[] {
  let acc: { ts: Term[]; cs: Formula[] }[] = [{ ts: [], cs: [] }];
  for (const p of parts) {
    const next: { ts: Term[]; cs: Formula[] }[] = [];
    for (const x of acc) for (const y of p) next.push({ ts: [...x.ts, y.term], cs: [...x.cs, ...y.conds] });
    acc = next;
  }
  return acc.map(x => ({ term: build(x.ts), conds: x.cs }));
}
function expandTerm(t: Term): TV[] {
  if (t.kind === 'ite') {
    const out: TV[] = [];
    for (const x of expandTerm(t.then)) out.push({ term: x.term, conds: [t.cond, ...x.conds] });
    for (const x of expandTerm(t.else)) out.push({ term: x.term, conds: [{ kind: 'not', arg: t.cond }, ...x.conds] });
    return out;
  }
  if (t.kind === 'const' || t.kind === 'var') return [{ term: t, conds: [] }];
  if (t.kind === 'add') return productTV(t.args.map(expandTerm), xs => ({ kind: 'add', args: xs }));
  if (t.kind === 'sub') return productTV([expandTerm(t.left), expandTerm(t.right)], xs => ({ kind: 'sub', left: xs[0], right: xs[1] }));
  if (t.kind === 'neg') return productTV([expandTerm(t.arg)], xs => ({ kind: 'neg', arg: xs[0] }));
  if (t.kind === 'scale') return productTV([expandTerm(t.arg)], xs => ({ kind: 'scale', k: t.k, arg: xs[0] }));
  if (t.kind === 'div_k') return productTV([expandTerm(t.arg)], xs => ({ kind: 'div_k', arg: xs[0], d: t.d }));
  if (t.kind === 'mod_k') return productTV([expandTerm(t.arg)], xs => ({ kind: 'mod_k', arg: xs[0], d: t.d }));
  if (t.kind === 'to_int') return productTV([expandTerm(t.arg)], xs => ({ kind: 'to_int', arg: xs[0] }));
  return productTV(t.args.map(expandTerm), xs => ({ kind: 'app', fn: t.fn, args: xs }));
}
function andPaths(a: Lit[][], b: Lit[][]): Lit[][] {
  const out: Lit[][] = [];
  for (const x of a) for (const y of b) out.push([...x, ...y]);
  return out;
}
function atomVariants(l: Lit, terms: Term[]): Lit[][] {
  const variants = productTV(terms.map(expandTerm), xs => ({ kind: 'add', args: xs } as Term));
  const out: Lit[][] = [];
  for (const v of variants) {
    let cp: Lit[][] = [[]];
    for (const c of v.conds) cp = andPaths(cp, dnf(c));
    const atom: Lit = l.k === 'cmp'
      ? { ...l, left: (v.term as any).args[0], right: (v.term as any).args[1] }
      : { ...l, arg: (v.term as any).args[0] };
    for (const p of cp) out.push([...p, atom]);
  }
  return out;
}
function dnf(f: Formula, polarity = true): Lit[][] {
  switch (f.kind) {
    case 'bool': return f.value === polarity ? [[]] : [];
    case 'bvar': return [[{ k: 'bool', name: f.name, value: polarity }]];
    case 'not': return dnf(f.arg, !polarity);
    case 'and': {
      const xs = polarity ? f.args : f.args.map(x => ({ kind: 'not', arg: x } as Formula));
      if (polarity) return xs.reduce((a, x) => andPaths(a, dnf(x)), [[]] as Lit[][]);
      return xs.reduce((a, x) => a.flatMap(y => dnf(x).map(z => [...y, ...z])), [] as Lit[][]);
    }
    case 'or': {
      if (polarity) return f.args.flatMap(x => dnf(x));
      return f.args.reduce((a, x) => andPaths(a, dnf(x, false)), [[]] as Lit[][]);
    }
    case 'implies':
      return dnf({ kind: 'or', args: [{ kind: 'not', arg: f.left }, f.right] }, polarity);
    case 'iff':
      return polarity
        ? [...andPaths(dnf(f.left), dnf(f.right)), ...andPaths(dnf(f.left, false), dnf(f.right, false))]
        : [...andPaths(dnf(f.left), dnf(f.right, false)), ...andPaths(dnf(f.left, false), dnf(f.right))];
    case 'b_ite':
      return polarity
        ? [...andPaths(dnf(f.cond), dnf(f.then)), ...andPaths(dnf(f.cond, false), dnf(f.else))]
        : [...andPaths(dnf(f.cond), dnf(f.then, false)), ...andPaths(dnf(f.cond, false), dnf(f.else, false))];
    case 'cmp': {
      let op = polarity ? f.op : eqOp(f.op);
      if (op === '!=') return [
        ...dnf({ kind: 'cmp', op: '<', left: f.left, right: f.right }),
        ...dnf({ kind: 'cmp', op: '>', left: f.left, right: f.right })
      ];
      return atomVariants({ k: 'cmp', op: op as any, left: f.left, right: f.right }, [f.left, f.right]);
    }
    case 'is_int':
      return atomVariants({ k: 'int', arg: f.arg, positive: polarity }, [f.arg]);
  }
}
function collectVarsTerm(t: Term, out: Map<string, Sort>): void {
  switch (t.kind) {
    case 'var': {
      const old = out.get(t.name);
      if (old && old !== t.sort) throw new Error(`conflicting sort for ${t.name}`);
      out.set(t.name, t.sort); return;
    }
    case 'const': return;
    case 'add': t.args.forEach(x => collectVarsTerm(x, out)); return;
    case 'sub': collectVarsTerm(t.left, out); collectVarsTerm(t.right, out); return;
    case 'neg': case 'scale': case 'div_k': case 'mod_k': case 'to_int': collectVarsTerm(t.arg, out); return;
    case 'app': t.args.forEach(x => collectVarsTerm(x, out)); return;
    case 'ite': collectVarsFormula(t.cond, out); collectVarsTerm(t.then, out); collectVarsTerm(t.else, out); return;
  }
}
function collectVarsFormula(f: Formula, out: Map<string, Sort>): void {
  switch (f.kind) {
    case 'is_int': collectVarsTerm(f.arg, out); return;
    case 'cmp': collectVarsTerm(f.left, out); collectVarsTerm(f.right, out); return;
    case 'not': collectVarsFormula(f.arg, out); return;
    case 'and': case 'or': f.args.forEach(x => collectVarsFormula(x, out)); return;
    case 'implies': case 'iff': collectVarsFormula(f.left, out); collectVarsFormula(f.right, out); return;
    case 'b_ite': collectVarsFormula(f.cond, out); collectVarsFormula(f.then, out); collectVarsFormula(f.else, out); return;
    default: return;
  }
}
function blankState(all: Map<string, Sort>): State {
  const s: State = { cs: [], rows: [], ints: new Set(), vars: new Set(), apps: [], appCache: new Map(), counter: 0 };
  for (const [n, sort] of all) {
    const id = `v:${n}`; s.vars.add(id);
    if (sort === 'int') s.ints.add(id);
  }
  return s;
}
function fresh(s: State, integer: boolean): string {
  const id = `i:${s.counter++}`;
  s.vars.add(id);
  if (integer) s.ints.add(id);
  return id;
}
function addLe(s: State, e: Aff, strict: boolean, label: string, sign: Rat = R1): void {
  s.cs.push({ e, strict, cert: new Map([[label, sign]]) });
}
function addEq(s: State, e: Aff, label: string): void {
  s.rows.push(e);
  addLe(s, e, false, label, R1);
  addLe(s, affScale(RN1, e), false, label, RN1);
}
function compileTerm(t: Term, s: State, label: string): Aff {
  switch (t.kind) {
    case 'const': return aff(t.value);
    case 'var': {
      const id = `v:${t.name}`; s.vars.add(id); if (t.sort === 'int') s.ints.add(id);
      return aff(R0, new Map([[id, R1]]));
    }
    case 'add': return t.args.reduce((a, x) => affAdd(a, compileTerm(x, s, label)), aff());
    case 'sub': return affSub(compileTerm(t.left, s, label), compileTerm(t.right, s, label));
    case 'neg': return affScale(RN1, compileTerm(t.arg, s, label));
    case 'scale': return affScale(t.k, compileTerm(t.arg, s, label));
    case 'to_int': {
      const x = compileTerm(t.arg, s, label), q = fresh(s, true);
      const qf = aff(R0, new Map([[q, R1]]));
      addLe(s, affSub(qf, x), false, label);
      addLe(s, affSub(x, affAdd(qf, aff(R1))), true, label);
      return qf;
    }
    case 'div_k': case 'mod_k': {
      if (t.d === 0n) throw new Error("div/mod by zero");
      const x = compileTerm(t.arg, s, label);
      const z = fresh(s, true), q = fresh(s, true), r = fresh(s, true);
      const zf = aff(R0, new Map([[z, R1]])), qf = aff(R0, new Map([[q, R1]])), rf = aff(R0, new Map([[r, R1]]));
      addEq(s, affSub(x, zf), label);
      addEq(s, affSub(x, affAdd(affScale(rat(t.d), qf), rf)), label);
      addLe(s, affScale(RN1, rf), false, label);
      addLe(s, affSub(rf, aff(abs(t.d))), true, label);
      return t.kind === 'div_k' ? qf : rf;
    }
    case 'app': {
      const args = t.args.map(x => compileTerm(x, s, label));
      const key = `${t.fn}(${t.args.map(termKey).join(',')})`;
      let out = s.appCache.get(key);
      if (!out) {
        out = fresh(s, false); s.appCache.set(key, out);
        s.apps.push({ fn: t.fn, args, out, labels: new Set([label]) });
      } else {
        const a = s.apps.find(x => x.out === out);
        if (a) a.labels.add(label);
      }
      return aff(R0, new Map([[out, R1]]));
    }
    case 'ite': throw new Error("unexpanded ite");
  }
}
function compileLit(s: State, lit: Lit, label: string, bools: Map<string, boolean>): boolean {
  if (lit.k === 'bool') {
    const old = bools.get(lit.name);
    if (old !== undefined && old !== lit.value) return false;
    bools.set(lit.name, lit.value); return true;
  }
  if (lit.k === 'cmp') {
    const e = affSub(compileTerm(lit.left, s, label), compileTerm(lit.right, s, label));
    switch (lit.op) {
      case '<=': addLe(s, e, false, label); break;
      case '<': addLe(s, e, true, label); break;
      case '>=': addLe(s, affScale(RN1, e), false, label); break;
      case '>': addLe(s, affScale(RN1, e), true, label); break;
      case '=': addEq(s, e, label); break;
      default: return false;
    }
    return true;
  }
  const x = compileTerm(lit.arg, s, label), q = fresh(s, true);
  const qf = aff(R0, new Map([[q, R1]]));
  if (lit.positive) addEq(s, affSub(x, qf), label);
  else {
    addLe(s, affSub(qf, x), true, label);
    addLe(s, affSub(x, affAdd(qf, aff(R1))), true, label);
  }
  return true;
}
function cloneState(s: State): State {
  return {
    cs: [...s.cs], rows: [...s.rows], ints: new Set(s.ints), vars: new Set(s.vars),
    apps: s.apps.map(a => ({ fn: a.fn, args: a.args, out: a.out, labels: new Set(a.labels) })),
    appCache: new Map(s.appCache), counter: s.counter
  };
}
function scaleConstraint(c: Constraint, k: Rat): Constraint {
  const cert = new Map<string, Rat>();
  for (const [l, v] of c.cert) cert.set(l, mul(k, v));
  return { e: affScale(k, c.e), strict: c.strict, cert };
}
function combineCert(a: Map<string, Rat>, ka: Rat, b: Map<string, Rat>, kb: Rat): Map<string, Rat> {
  const out = new Map<string, Rat>();
  for (const [l, v] of a) out.set(l, mul(v, ka));
  for (const [l, v] of b) {
    const z = add(out.get(l) || R0, mul(v, kb));
    if (z.num === 0n) out.delete(l); else out.set(l, z);
  }
  return out;
}
function contradiction(cs: Constraint[]): Constraint | undefined {
  for (const c of cs) if (c.e.a.size === 0 &&
    (cmp(c.e.c, R0) > 0 || (c.strict && c.e.c.num === 0n))) return c;
  return undefined;
}
function farkas(c: Constraint): FarkasCert {
  const multipliers: Record<string, Rat> = Object.create(null);
  for (const [l, v] of c.cert) if (v.num !== 0n) multipliers[l] = v;
  return { multipliers };
}
type LPResult = { model?: Map<string, Rat>; cert?: FarkasCert };
function lp(cs0: Constraint[], vars0: Set<string>): LPResult {
  let cs = cs0.map(c => ({ e: aff(c.e.c, c.e.a), strict: c.strict, cert: new Map(c.cert) }));
  const vars = [...vars0].sort();
  const bad0 = contradiction(cs);
  if (bad0) return { cert: farkas(bad0) };
  const stages: { v: string; cs: Constraint[] }[] = [];
  for (const v of vars) {
    stages.push({ v, cs });
    const pos: Constraint[] = [], negs: Constraint[] = [], zero: Constraint[] = [];
    for (const c of cs) {
      const a = c.e.a.get(v) || R0;
      if (a.num > 0n) pos.push(c);
      else if (a.num < 0n) negs.push(c);
      else zero.push(c);
    }
    const next = [...zero];
    for (const p of pos) for (const n of negs) {
      const ap = p.e.a.get(v)!, an = n.e.a.get(v)!;
      const kp = neg(an), kn = ap;
      const e = affAdd(affScale(kp, p.e), affScale(kn, n.e));
      const cert = combineCert(p.cert, kp, n.cert, kn);
      next.push({ e, strict: p.strict || n.strict, cert });
    }
    cs = next.map(c => {
      const a = new Map(c.e.a); a.delete(v);
      return { e: aff(c.e.c, a), strict: c.strict, cert: c.cert };
    });
    const bad = contradiction(cs);
    if (bad) return { cert: farkas(bad) };
  }
  const model = new Map<string, Rat>();
  for (let i = stages.length - 1; i >= 0; i--) {
    const { v, cs: stage } = stages[i];
    let lo: Rat | undefined, hi: Rat | undefined, loStrict = false, hiStrict = false;
    for (const c of stage) {
      const a = c.e.a.get(v) || R0;
      if (a.num === 0n) continue;
      const rest = aff(c.e.c, new Map([...c.e.a].filter(([k]) => k !== v)));
      let bound = neg(rest.c);
      for (const [k, z] of rest.a) bound = sub(bound, mul(z, model.get(k) || R0));
      bound = div(bound, a);
      if (a.num > 0n) {
        if (!hi || cmp(bound, hi) < 0) { hi = bound; hiStrict = c.strict; }
        else if (cmp(bound, hi) === 0) hiStrict ||= c.strict;
      } else {
        if (!lo || cmp(bound, lo) > 0) { lo = bound; loStrict = c.strict; }
        else if (cmp(bound, lo) === 0) loStrict ||= c.strict;
      }
    }
    let x: Rat;
    if (lo && hi) {
      const z = cmp(lo, hi);
      if (z > 0 || (z === 0 && (loStrict || hiStrict))) return {};
      x = z === 0 ? lo : div(add(lo, hi), rat(2n));
    } else if (lo) x = loStrict ? add(lo, R1) : lo;
    else if (hi) x = hiStrict ? sub(hi, R1) : hi;
    else x = R0;
    model.set(v, x);
  }
  for (const v of vars) if (!model.has(v)) model.set(v, R0);
  return { model };
}
function integerRowsInconsistent(rows: Aff[], ints: Set<string>, vars: Set<string>): boolean {
  if (!rows.length || !ints.size) return false;
  let m = rows.map(r => {
    const a = new Map(r.a);
    return { c: r.c, a };
  });
  let rank = 0;
  const realVars = [...vars].filter(v => !ints.has(v)).sort();
  for (const v of realVars) {
    let p = -1;
    for (let i = rank; i < m.length; i++) if ((m[i].a.get(v) || R0).num !== 0n) { p = i; break; }
    if (p < 0) continue;
    [m[rank], m[p]] = [m[p], m[rank]];
    const pivot = m[rank].a.get(v)!;
    m[rank].c = div(m[rank].c, pivot);
    for (const [k, z] of m[rank].a) m[rank].a.set(k, div(z, pivot));
    for (let i = 0; i < m.length; i++) if (i !== rank) {
      const f = m[i].a.get(v) || R0;
      if (f.num === 0n) continue;
      m[i].c = sub(m[i].c, mul(f, m[rank].c));
      for (const [k, z] of m[rank].a) {
        const w = sub(m[i].a.get(k) || R0, mul(f, z));
        if (w.num === 0n) m[i].a.delete(k); else m[i].a.set(k, w);
      }
    }
    rank++;
  }
  m = m.filter(r => [...r.a.keys()].every(v => ints.has(v)));
  rank = 0;
  const intVars = [...ints].sort();
  for (const v of intVars) {
    let p = -1;
    for (let i = rank; i < m.length; i++) if ((m[i].a.get(v) || R0).num !== 0n) { p = i; break; }
    if (p < 0) continue;
    [m[rank], m[p]] = [m[p], m[rank]];
    const pivot = m[rank].a.get(v)!;
    m[rank].c = div(m[rank].c, pivot);
    for (const [k, z] of m[rank].a) m[rank].a.set(k, div(z, pivot));
    for (let i = 0; i < m.length; i++) if (i !== rank) {
      const f = m[i].a.get(v) || R0;
      if (f.num === 0n) continue;
      m[i].c = sub(m[i].c, mul(f, m[rank].c));
      for (const [k, z] of m[rank].a) {
        const w = sub(m[i].a.get(k) || R0, mul(f, z));
        if (w.num === 0n) m[i].a.delete(k); else m[i].a.set(k, w);
      }
    }
    rank++;
  }
  for (const r of m) {
    let den = r.c.den;
    for (const z of r.a.values()) den = den / gcd(den, z.den) * z.den;
    const cc = r.c.num * (den / r.c.den);
    let g = 0n;
    for (const z of r.a.values()) g = gcd(g, z.num * (den / z.den));
    if (g === 0n) { if (cc !== 0n) return true; }
    else if ((-cc) % g !== 0n) return true;
  }
  return false;
}
type IntSolve = { model?: Map<string, Rat>; cert?: FarkasCert };
function solveIntegers(cs: Constraint[], rows: Aff[], ints: Set<string>, vars: Set<string>, budget: { n: number }): IntSolve {
  if (++budget.n > 30000) return {};
  if (integerRowsInconsistent(rows, ints, vars)) return {};
  const p = lp(cs, vars);
  if (!p.model) return { cert: p.cert };
  let bad: string | undefined;
  for (const v of ints) if ((p.model.get(v) || R0).den !== 1n) { bad = v; break; }
  if (!bad) return { model: p.model };
  const x = p.model.get(bad)!;
  const fl = floorRat(x), ce = fl + 1n;
  const le: Aff = aff(rat(-fl), new Map([[bad, R1]]));
  const ge: Aff = aff(rat(ce), new Map([[bad, RN1]]));
  const c1: Constraint = { e: le, strict: false, cert: new Map() };
  const c2: Constraint = { e: ge, strict: false, cert: new Map() };
  const a = solveIntegers([...cs, c1], rows, ints, vars, budget);
  if (a.model) return a;
  return solveIntegers([...cs, c2], rows, ints, vars, budget);
}
function appClauses(s: State): Constraint[][][] {
  const clauses: Constraint[][][] = [];
  for (let i = 0; i < s.apps.length; i++) for (let j = i + 1; j < s.apps.length; j++) {
    const a = s.apps[i], b = s.apps[j];
    if (a.fn !== b.fn || a.args.length !== b.args.length || a.out === b.out) continue;
    const al = [...a.labels][0] || [...b.labels][0] || "";
    const opts: Constraint[][] = [];
    const outEq = aff(R0, new Map([[a.out, R1], [b.out, RN1]]));
    opts.push([{ e: outEq, strict: false, cert: new Map([[al, R1]]) }]);
    for (let k = 0; k < a.args.length; k++) {
      const d = affSub(a.args[k], b.args[k]);
      opts.push([{ e: d, strict: true, cert: new Map([[al, R1]]) }]);
      opts.push([{ e: affScale(RN1, d), strict: true, cert: new Map([[al, R1]]) }]);
    }
    clauses.push(opts);
  }
  return clauses;
}
function evalAff(e: Aff, m: Map<string, Rat>): Rat {
  let x = e.c;
  for (const [v, a] of e.a) x = add(x, mul(a, m.get(v) || R0));
  return x;
}
function appKey(fn: string, args: Rat[]): string {
  return `${fn}(${args.map(ratKey).join(',')})`;
}
function buildModel(comp: Compiled, m: Map<string, Rat>, all: Map<string, Sort>): Model {
  const nums: Record<string, Rat> = Object.create(null);
  for (const [n, sort] of all) {
    let v = m.get(`v:${n}`) || R0;
    if (sort === 'int' && v.den !== 1n) v = rat(floorRat(v));
    nums[n] = v;
  }
  const bools: Record<string, boolean> = Object.create(null);
  for (const [n, v] of comp.bools) bools[n] = v;
  const fns: Record<string, Rat> = Object.create(null);
  for (const a of comp.state.apps) {
    const key = appKey(a.fn, a.args.map(x => evalAff(x, m)));
    const value = m.get(a.out) || R0;
    fns[key] = value;
  }
  return { bools, nums, fns };
}
function solveCompiled(comp: Compiled): { model?: Model; cert?: FarkasCert } {
  const clauses = appClauses(comp.state);
  const budget = { n: 0 };
  function arrangements(i: number, cs: Constraint[], rows: Aff[]): IntSolve {
    if (i === clauses.length)
      return solveIntegers(cs, rows, comp.state.ints, comp.state.vars, budget);
    for (const opt of clauses[i]) {
      const r = arrangements(i + 1, [...cs, ...opt], rows);
      if (r.model) return r;
    }
    return {};
  }
  const r = arrangements(0, comp.state.cs, comp.state.rows);
  return r.model ? { model: buildModel(comp, r.model, (comp as any).all || new Map()) } : { cert: r.cert };
}
type Assertion = { label: string; formula: Formula };
function pureLra(assertions: Assertion[], sorts: Map<string, Sort>): boolean {
  if ([...sorts.values()].some(x => x === 'int')) return false;
  return assertions.every(a => a.formula.kind === 'cmp' &&
    ['<=', '<', '>=', '>', '='].includes(a.formula.op));
}
function solveAssertions(assertions: Assertion[]): { model?: Model; cert?: FarkasCert } {
  const all = new Map<string, Sort>();
  for (const a of assertions) collectVarsFormula(a.formula, all);
  let paths: { lits: { lit: Lit; label: string }[] }[] = [{ lits: [] }];
  for (const a of assertions) {
    const ds = dnf(a.formula);
    const next: typeof paths = [];
    for (const p of paths) for (const d of ds)
      next.push({ lits: [...p.lits, ...d.map(lit => ({ lit, label: a.label }))] });
    paths = next;
    if (!paths.length) return {};
  }
  let lastCert: FarkasCert | undefined;
  for (const p of paths) {
    const s = blankState(all), bools = new Map<string, boolean>();
    let ok = true;
    for (const x of p.lits) if (!compileLit(s, x.lit, x.label, bools)) { ok = false; break; }
    if (!ok) continue;
    const comp: Compiled = { state: s, bools };
    (comp as any).all = all;
    const r = solveCompiled(comp);
    if (r.model) return r;
    if (r.cert) lastCert = r.cert;
  }
  return { cert: lastCert };
}

export class UfliraSolver {
  private active = new Map<string, Formula>();
  private frames: string[][] = [[]];

  push(): void { this.frames.push([]); }
  pop(): void {
    if (this.frames.length === 1) throw new Error("pop from empty stack");
    const f = this.frames.pop()!;
    for (const l of f) this.active.delete(l);
  }
  assert(label: string, formula: Formula): void {
    if (this.active.has(label)) throw new Error(`duplicate label: ${label}`);
    const sorts = new Map<string, Sort>();
    for (const f of this.active.values()) collectVarsFormula(f, sorts);
    collectVarsFormula(formula, sorts);
    this.active.set(label, formula);
    this.frames[this.frames.length - 1].push(label);
  }
  check(): CheckResult {
    return this.checkSet([...this.active].map(([label, formula]) => ({ label, formula })));
  }
  checkWithAssumptions(assumptions: Array<{ label: string; formula: Formula }>): CheckResult {
    const labels = new Set(this.active.keys());
    for (const a of assumptions) {
      if (labels.has(a.label)) throw new Error(`duplicate label: ${a.label}`);
      labels.add(a.label);
    }
    const sorts = new Map<string, Sort>();
    for (const f of this.active.values()) collectVarsFormula(f, sorts);
    for (const a of assumptions) collectVarsFormula(a.formula, sorts);
    return this.checkSet([
      ...[...this.active].map(([label, formula]) => ({ label, formula })),
      ...assumptions
    ]);
  }
  private checkSet(assertions: Assertion[]): CheckResult {
    let sorts = new Map<string, Sort>();
    try { for (const a of assertions) collectVarsFormula(a.formula, sorts); }
    catch { throw new Error("conflicting variable sorts"); }
    const first = solveAssertions(assertions);
    if (first.model) return { status: 'sat', model: first.model };
    let core = assertions.slice();
    for (let i = 0; i < core.length;) {
      const trial = core.filter((_, j) => j !== i);
      if (!solveAssertions(trial).model) core = trial;
      else i++;
    }
    const reduced = solveAssertions(core);
    const labels = [...new Set(core.map(x => x.label))];
    if (pureLra(assertions, sorts) && reduced.cert) {
      const multipliers: Record<string, Rat> = Object.create(null);
      for (const [l, v] of Object.entries(reduced.cert.multipliers))
        if (v.num !== 0n) multipliers[l] = v;
      return { status: 'unsat', core: labels, farkas: { multipliers } };
    }
    return { status: 'unsat', core: labels };
  }
}
