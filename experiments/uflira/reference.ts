// Verified QF_UFLIRA SMT Solver — Reference Implementation
// Exact BigInt Infinitesimal Simplex (Bland's rule + Farkas certs)
// + Unimodular Column-Reduction (HNF) Diophantine Equality Solver
// + GCD Inequality Tightening & Implicit-Equality Extraction
// + Finite-Domain-Prioritized Branch-and-Bound
// + Boute Euclidean div_k/mod_k, to_int, is_int / !is_int
// + Proof-Producing Congruence Closure + Non-Convex EUF <-> LIRA Nelson-Oppen
// + ITE Lifting + Incremental push/pop + Compact Unsat Cores

export interface Rat { readonly num: bigint; readonly den: bigint; }
export type Sort = 'int' | 'real';

function absBig(n: bigint): bigint { return n < 0n ? -n : n; }
function gcdBig(a: bigint, b: bigint): bigint {
  let x = absBig(a), y = absBig(b);
  while (y !== 0n) { const t = x % y; x = y; y = t; }
  return x === 0n ? 1n : x;
}
function lcmBig(a: bigint, b: bigint): bigint {
  if (a === 0n || b === 0n) return 1n;
  return (absBig(a) / gcdBig(a, b)) * absBig(b);
}
function floorDiv(a: bigint, b: bigint): bigint {
  const q = a / b;
  const r = a % b;
  return r < 0n ? q - 1n : q;
}
function ceilDiv(a: bigint, b: bigint): bigint {
  return -floorDiv(-a, b);
}

const ZERO: Rat = { num: 0n, den: 1n };
const ONE: Rat = { num: 1n, den: 1n };
const NEG_ONE: Rat = { num: -1n, den: 1n };

export function rat(num: bigint, den: bigint = 1n): Rat {
  if (den === 0n) throw new Error('Division by zero');
  if (num === 0n) return ZERO;
  let n = num, d = den;
  if (d < 0n) { n = -n; d = -d; }
  const g = gcdBig(n, d);
  return { num: n / g, den: d / g };
}

const rIsZero = (a: Rat): boolean => a.num === 0n;
const rIsInt = (a: Rat): boolean => a.den === 1n;
const rEq = (a: Rat, b: Rat): boolean => a.num === b.num && a.den === b.den;
const rCmp = (a: Rat, b: Rat): number => {
  const l = a.num * b.den, r = b.num * a.den;
  return l < r ? -1 : l > r ? 1 : 0;
};
const rNeg = (a: Rat): Rat => (a.num === 0n ? ZERO : { num: -a.num, den: a.den });
const rAdd = (a: Rat, b: Rat): Rat => {
  if (a.num === 0n) return b;
  if (b.num === 0n) return a;
  return a.den === b.den ? rat(a.num + b.num, a.den) : rat(a.num * b.den + b.num * a.den, a.den * b.den);
};
const rSub = (a: Rat, b: Rat): Rat => rAdd(a, rNeg(b));
const rMul = (a: Rat, b: Rat): Rat => (a.num === 0n || b.num === 0n ? ZERO : rat(a.num * b.num, a.den * b.den));
const rDiv = (a: Rat, b: Rat): Rat => {
  if (b.num === 0n) throw new Error('Division by zero');
  return a.num === 0n ? ZERO : rat(a.num * b.den, a.den * b.num);
};
const rFloor = (a: Rat): bigint => floorDiv(a.num, a.den);
const rFrac = (a: Rat): Rat => rSub(a, rat(rFloor(a), 1n));
const rStr = (r: Rat): string => (r.den === 1n ? `${r.num}` : `${r.num}/${r.den}`);

interface InfRat { readonly q: Rat; readonly e: Rat; }
const INF_ZERO: InfRat = { q: ZERO, e: ZERO };
const infFromRat = (q: Rat): InfRat => ({ q, e: ZERO });
const infAdd = (a: InfRat, b: InfRat): InfRat => ({ q: rAdd(a.q, b.q), e: rAdd(a.e, b.e) });
const infSub = (a: InfRat, b: InfRat): InfRat => ({ q: rSub(a.q, b.q), e: rSub(a.e, b.e) });
const infScale = (k: Rat, a: InfRat): InfRat => ({ q: rMul(k, a.q), e: rMul(k, a.e) });
const infCmp = (a: InfRat, b: InfRat): number => {
  const cq = rCmp(a.q, b.q);
  return cq !== 0 ? cq : rCmp(a.e, b.e);
};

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

interface LinExpr { coeffs: Map<number, Rat>; constant: Rat; }
const linConst = (c: Rat): LinExpr => ({ coeffs: new Map(), constant: c });
const linVar = (v: number): LinExpr => ({ coeffs: new Map([[v, ONE]]), constant: ZERO });
const linAdd = (a: LinExpr, b: LinExpr, scaleB: Rat = ONE): LinExpr => {
  const out = new Map<number, Rat>(a.coeffs);
  for (const [v, c] of b.coeffs) {
    const nv = rAdd(out.get(v) ?? ZERO, rMul(c, scaleB));
    if (rIsZero(nv)) out.delete(v); else out.set(v, nv);
  }
  return { coeffs: out, constant: rAdd(a.constant, rMul(b.constant, scaleB)) };
};
const linScale = (k: Rat, a: LinExpr): LinExpr => {
  if (rIsZero(k)) return linConst(ZERO);
  const out = new Map<number, Rat>();
  for (const [v, c] of a.coeffs) out.set(v, rMul(k, c));
  return { coeffs: out, constant: rMul(k, a.constant) };
};

// Exact Integer Linear Equality Feasibility (Column-Oriented HNF)
function checkIntEqualitiesFeasible(
  eqExprs: Array<{ expr: LinExpr; reason: number[] }>,
  intVarSet: Set<number>
): { feasible: true } | { feasible: false; reasons: number[] } {
  const intEqs: Array<{ coeffs: Map<number, bigint>; rhs: bigint; reason: number[] }> = [];
  const varSet = new Set<number>();

  for (const eq of eqExprs) {
    let allInt = true;
    for (const v of eq.expr.coeffs.keys()) {
      if (!intVarSet.has(v)) { allInt = false; break; }
    }
    if (!allInt || eq.expr.coeffs.size === 0) continue;

    let L = eq.expr.constant.den;
    for (const c of eq.expr.coeffs.values()) L = lcmBig(L, c.den);
    const coeffs = new Map<number, bigint>();
    let g = 0n;
    for (const [v, c] of eq.expr.coeffs) {
      const iv = c.num * (L / c.den);
      if (iv !== 0n) {
        coeffs.set(v, iv);
        g = gcdBig(g, iv);
      }
    }
    const rhs = -eq.expr.constant.num * (L / eq.expr.constant.den);
    if (g === 0n) {
      if (rhs !== 0n) return { feasible: false, reasons: eq.reason };
      continue;
    }
    if (absBig(rhs) % g !== 0n) return { feasible: false, reasons: eq.reason };
    for (const v of coeffs.keys()) varSet.add(v);
    intEqs.push({ coeffs, rhs, reason: eq.reason });
  }

  if (intEqs.length <= 1) return { feasible: true };

  const cols = Array.from(varSet);
  const colIdx = new Map<number, number>();
  cols.forEach((v, i) => colIdx.set(v, i));
  const m = intEqs.length;
  const n = cols.length;
  const A: bigint[][] = Array.from({ length: m }, (_, i) => {
    const row = new Array<bigint>(n).fill(0n);
    for (const [v, c] of intEqs[i].coeffs) row[colIdx.get(v)!] = c;
    return row;
  });
  const b: bigint[] = intEqs.map((e) => e.rhs);
  const allReasons = Array.from(new Set(intEqs.flatMap((e) => e.reason)));

  let pivRow = 0;
  let pivCol = 0;
  while (pivRow < m && pivCol < n) {
    let nz = -1;
    for (let j = pivCol; j < n; j++) {
      if (A[pivRow][j] !== 0n) { nz = j; break; }
    }
    if (nz === -1) { pivRow++; continue; }
    while (true) {
      let minCol = -1;
      let minAbs = 0n;
      let nonZeroCount = 0;
      for (let j = pivCol; j < n; j++) {
        const av = absBig(A[pivRow][j]);
        if (av !== 0n) {
          nonZeroCount++;
          if (minCol === -1 || av < minAbs) { minCol = j; minAbs = av; }
        }
      }
      if (nonZeroCount === 0) break;
      if (minCol !== pivCol) {
        for (let i = 0; i < m; i++) { const t = A[i][pivCol]; A[i][pivCol] = A[i][minCol]; A[i][minCol] = t; }
      }
      if (nonZeroCount === 1) break;
      const pVal = A[pivRow][pivCol];
      for (let j = pivCol + 1; j < n; j++) {
        if (A[pivRow][j] === 0n) continue;
        const q = A[pivRow][j] / pVal;
        for (let i = 0; i < m; i++) A[i][j] -= q * A[i][pivCol];
      }
    }
    if (A[pivRow][pivCol] < 0n) {
      for (let i = 0; i < m; i++) A[i][pivCol] = -A[i][pivCol];
    }
    pivRow++;
    pivCol++;
  }

  const y = new Array<bigint>(pivCol).fill(0n);
  let colUsed = 0;
  for (let i = 0; i < m; i++) {
    let sum = 0n;
    for (let j = 0; j < colUsed; j++) sum += A[i][j] * y[j];
    const rem = b[i] - sum;
    if (colUsed < pivCol && A[i][colUsed] !== 0n) {
      const diag = A[i][colUsed];
      if (rem % diag !== 0n) return { feasible: false, reasons: allReasons };
      y[colUsed] = rem / diag;
      colUsed++;
    } else if (rem !== 0n) {
      return { feasible: false, reasons: allReasons };
    }
  }
  return { feasible: true };
}

// Dutertre-de Moura Exact Infinitesimal Simplex with Bland's Rule
interface SimplexBound { val: InfRat; reasonId: number; }
type BoundResult = { ok: true } | { ok: false; reasons: number[]; farkas: Map<number, Rat> };

class ExactSimplex {
  basic = new Set<number>();
  rows = new Map<number, Map<number, Rat>>();
  vals = new Map<number, InfRat>();
  lower = new Map<number, SimplexBound>();
  upper = new Map<number, SimplexBound>();
  private nextSlackId: number;
  private conToSlack = new Map<number, number>();

  constructor(numVars: number) {
    this.nextSlackId = numVars;
    for (let i = 0; i < numVars; i++) this.vals.set(i, INF_ZERO);
  }

  getVal(v: number): InfRat { return this.vals.get(v) ?? INF_ZERO; }

  private updateNonBasic(n: number, newVal: InfRat): void {
    const delta = infSub(newVal, this.getVal(n));
    if (rIsZero(delta.q) && rIsZero(delta.e)) return;
    this.vals.set(n, newVal);
    for (const [b, row] of this.rows) {
      const c = row.get(n);
      if (c) this.vals.set(b, infAdd(this.getVal(b), infScale(c, delta)));
    }
  }

  private pivot(b: number, n: number): void {
    const row = this.rows.get(b)!;
    const inv = rDiv(ONE, row.get(n)!);
    const newRow = new Map<number, Rat>([[b, inv]]);
    for (const [j, c] of row) if (j !== n) newRow.set(j, rMul(rNeg(c), inv));
    this.rows.delete(b);
    this.basic.delete(b);
    this.basic.add(n);
    this.rows.set(n, newRow);
    for (const [ob, orow] of this.rows) {
      if (ob === n) continue;
      const coeff = orow.get(n);
      if (!coeff) continue;
      orow.delete(n);
      for (const [j, c] of newRow) {
        const nv = rAdd(orow.get(j) ?? ZERO, rMul(coeff, c));
        if (rIsZero(nv)) orow.delete(j); else orow.set(j, nv);
      }
    }
  }

  private extractConflict(b: number, violated: 'lb' | 'ub'): { reasons: number[]; farkas: Map<number, Rat> } {
    const row = this.rows.get(b)!;
    const reasons = new Set<number>();
    const farkas = new Map<number, Rat>();
    const addMult = (id: number, m: Rat) => {
      if (rIsZero(m)) return;
      reasons.add(id);
      const nv = rAdd(farkas.get(id) ?? ZERO, m);
      if (rIsZero(nv)) farkas.delete(id); else farkas.set(id, nv);
    };
    addMult((violated === 'lb' ? this.lower.get(b)! : this.upper.get(b)!).reasonId, ONE);
    for (const [n, a] of row) {
      if (violated === 'lb') {
        if (a.num > 0n) addMult(this.upper.get(n)!.reasonId, a);
        else addMult(this.lower.get(n)!.reasonId, rNeg(a));
      } else {
        if (a.num > 0n) addMult(this.lower.get(n)!.reasonId, a);
        else addMult(this.upper.get(n)!.reasonId, rNeg(a));
      }
    }
    return { reasons: Array.from(reasons), farkas };
  }

  private assertBound(v: number, dir: 'lb' | 'ub', bd: SimplexBound): BoundResult {
    if (dir === 'lb') {
      const curLb = this.lower.get(v);
      if (curLb && infCmp(bd.val, curLb.val) <= 0) return { ok: true };
      const curUb = this.upper.get(v);
      if (curUb && infCmp(bd.val, curUb.val) > 0) {
        const fk = new Map<number, Rat>([[bd.reasonId, ONE]]);
        fk.set(curUb.reasonId, rAdd(fk.get(curUb.reasonId) ?? ZERO, ONE));
        return { ok: false, reasons: bd.reasonId === curUb.reasonId ? [bd.reasonId] : [bd.reasonId, curUb.reasonId], farkas: fk };
      }
      this.lower.set(v, bd);
      if (!this.basic.has(v) && infCmp(this.getVal(v), bd.val) < 0) this.updateNonBasic(v, bd.val);
    } else {
      const curUb = this.upper.get(v);
      if (curUb && infCmp(bd.val, curUb.val) >= 0) return { ok: true };
      const curLb = this.lower.get(v);
      if (curLb && infCmp(bd.val, curLb.val) < 0) {
        const fk = new Map<number, Rat>([[bd.reasonId, ONE]]);
        fk.set(curLb.reasonId, rAdd(fk.get(curLb.reasonId) ?? ZERO, ONE));
        return { ok: false, reasons: bd.reasonId === curLb.reasonId ? [bd.reasonId] : [bd.reasonId, curLb.reasonId], farkas: fk };
      }
      this.upper.set(v, bd);
      if (!this.basic.has(v) && infCmp(this.getVal(v), bd.val) > 0) this.updateNonBasic(v, bd.val);
    }
    return { ok: true };
  }

  addLe(id: number, expr: LinExpr, strict: boolean): BoundResult {
    if (expr.coeffs.size === 0) {
      return (strict ? expr.constant.num < 0n : expr.constant.num <= 0n)
        ? { ok: true }
        : { ok: false, reasons: [id], farkas: new Map([[id, ONE]]) };
    }
    const s = this.nextSlackId++;
    const row = new Map<number, Rat>();
    for (const [v, c] of expr.coeffs) {
      if (this.basic.has(v)) {
        for (const [j, jc] of this.rows.get(v)!) {
          const nv = rAdd(row.get(j) ?? ZERO, rMul(c, jc));
          if (rIsZero(nv)) row.delete(j); else row.set(j, nv);
        }
      } else {
        const nv = rAdd(row.get(v) ?? ZERO, c);
        if (rIsZero(nv)) row.delete(v); else row.set(v, nv);
      }
    }
    let val = INF_ZERO;
    for (const [j, c] of row) val = infAdd(val, infScale(c, this.getVal(j)));
    this.basic.add(s);
    this.rows.set(s, row);
    this.vals.set(s, val);
    this.conToSlack.set(id, s);
    const rhs = rNeg(expr.constant);
    return this.assertBound(s, 'ub', { val: strict ? { q: rhs, e: NEG_ONE } : infFromRat(rhs), reasonId: id });
  }

  addEq(idPos: number, idNeg: number, expr: LinExpr): BoundResult {
    if (expr.coeffs.size === 0) {
      if (expr.constant.num === 0n) return { ok: true };
      const cid = expr.constant.num > 0n ? idPos : idNeg;
      return { ok: false, reasons: [cid], farkas: new Map([[cid, ONE]]) };
    }
    const r1 = this.addLe(idPos, expr, false);
    if (!r1.ok) return r1;
    const s = this.conToSlack.get(idPos)!;
    return this.assertBound(s, 'lb', { val: infFromRat(rNeg(expr.constant)), reasonId: idNeg });
  }

  solve(): { sat: true; values: Map<number, InfRat> } | { sat: false; reasons: number[]; farkas: Map<number, Rat> } {
    while (true) {
      let pickB = -1, violated: 'lb' | 'ub' = 'lb';
      for (const b of this.basic) {
        if (pickB !== -1 && b >= pickB) continue;
        const v = this.getVal(b);
        const lb = this.lower.get(b);
        if (lb && infCmp(v, lb.val) < 0) { pickB = b; violated = 'lb'; continue; }
        const ub = this.upper.get(b);
        if (ub && infCmp(v, ub.val) > 0) { pickB = b; violated = 'ub'; }
      }
      if (pickB === -1) return { sat: true, values: new Map(this.vals) };
      const row = this.rows.get(pickB)!;
      let pickN = -1;
      for (const [n, a] of row) {
        if (pickN !== -1 && n >= pickN) continue;
        const nv = this.getVal(n);
        const nlb = this.lower.get(n), nub = this.upper.get(n);
        const canInc = !nub || infCmp(nv, nub.val) < 0;
        const canDec = !nlb || infCmp(nv, nlb.val) > 0;
        if (violated === 'lb' ? ((a.num > 0n && canInc) || (a.num < 0n && canDec)) : ((a.num < 0n && canInc) || (a.num > 0n && canDec))) {
          pickN = n;
        }
      }
      if (pickN === -1) return { sat: false, ...this.extractConflict(pickB, violated) };
      const targetVal = violated === 'lb' ? this.lower.get(pickB)!.val : this.upper.get(pickB)!.val;
      const diff = infSub(targetVal, this.getVal(pickB));
      const newN = infAdd(this.getVal(pickN), infScale(rDiv(ONE, row.get(pickN)!), diff));
      this.updateNonBasic(pickN, newN);
      this.pivot(pickB, pickN);
    }
  }
}

function concretizeInfModel(
  numVars: number,
  infVals: Map<number, InfRat>,
  constraints: Array<{ expr: LinExpr }>,
  diseqs: Array<[number, number]>,
  intVarSet: Set<number>
): Rat[] {
  let maxDelta: Rat | null = null;
  const tighten = (qPos: Rat, ePos: Rat) => {
    if (qPos.num > 0n && ePos.num > 0n) {
      const b = rDiv(qPos, ePos);
      if (maxDelta === null || rCmp(b, maxDelta) < 0) maxDelta = b;
    }
  };
  for (const c of constraints) {
    let qS = c.expr.constant, eS = ZERO;
    for (const [v, coef] of c.expr.coeffs) {
      const iv = infVals.get(v) ?? INF_ZERO;
      qS = rAdd(qS, rMul(coef, iv.q));
      eS = rAdd(eS, rMul(coef, iv.e));
    }
    if (qS.num < 0n && eS.num > 0n) tighten(rNeg(qS), eS);
  }
  for (const [u, v] of diseqs) {
    const iu = infVals.get(u) ?? INF_ZERO, iv = infVals.get(v) ?? INF_ZERO;
    const dq = rSub(iu.q, iv.q), de = rSub(iu.e, iv.e);
    if (dq.num > 0n && de.num < 0n) tighten(dq, rNeg(de));
    else if (dq.num < 0n && de.num > 0n) tighten(rNeg(dq), de);
  }
  const delta = maxDelta === null ? ONE : rDiv(maxDelta, rat(2n, 1n));
  const out: Rat[] = [];
  for (let i = 0; i < numVars; i++) {
    const iv = infVals.get(i) ?? INF_ZERO;
    out.push(intVarSet.has(i) && rIsInt(iv.q) && rIsZero(iv.e) ? iv.q : rAdd(iv.q, rMul(delta, iv.e)));
  }
  return out;
}

// Proof-Producing Congruence Closure (EUF)
interface AppDef { varId: number; fn: string; argVarIds: number[]; }

class CongruenceClosure {
  private parent: number[];
  private size: number[];
  private adj = new Map<number, Array<{ to: number; reasons: number[] }>>();
  private apps: AppDef[];

  constructor(numVars: number, apps: AppDef[]) {
    this.parent = Array.from({ length: numVars }, (_, i) => i);
    this.size = new Array(numVars).fill(1);
    this.apps = apps;
  }
  clone(): CongruenceClosure {
    const c = new CongruenceClosure(0, this.apps);
    c.parent = [...this.parent];
    c.size = [...this.size];
    for (const [k, list] of this.adj) c.adj.set(k, list.map((e) => ({ to: e.to, reasons: [...e.reasons] })));
    return c;
  }
  find(x: number): number { while (this.parent[x] !== x) x = this.parent[x]; return x; }
  explain(x: number, y: number): number[] {
    if (x === y) return [];
    const seen = new Set<number>([x]);
    const q: Array<{ u: number; rs: number[] }> = [{ u: x, rs: [] }];
    while (q.length > 0) {
      const cur = q.shift()!;
      for (const e of this.adj.get(cur.u) ?? []) {
        if (seen.has(e.to)) continue;
        const nrs = Array.from(new Set([...cur.rs, ...e.reasons]));
        if (e.to === y) return nrs;
        seen.add(e.to);
        q.push({ u: e.to, rs: nrs });
      }
    }
    return [];
  }
  merge(a: number, b: number, reasons: number[]): void {
    const q: Array<[number, number, number[]]> = [[a, b, reasons]];
    while (q.length > 0) {
      const [x, y, rs] = q.shift()!;
      let rx = this.find(x), ry = this.find(y);
      if (rx === ry) continue;
      if (this.size[rx] < this.size[ry]) { const t = rx; rx = ry; ry = t; }
      this.parent[ry] = rx;
      this.size[rx] += this.size[ry];
      if (!this.adj.has(x)) this.adj.set(x, []);
      if (!this.adj.has(y)) this.adj.set(y, []);
      this.adj.get(x)!.push({ to: y, reasons: rs });
      this.adj.get(y)!.push({ to: x, reasons: rs });
      const sigMap = new Map<string, AppDef>();
      for (const app of this.apps) {
        const sig = `${app.fn}(${app.argVarIds.map((v) => this.find(v)).join(',')})`;
        const prev = sigMap.get(sig);
        if (prev) {
          if (this.find(prev.varId) !== this.find(app.varId)) {
            const crs = new Set<number>();
            for (let i = 0; i < app.argVarIds.length; i++) {
              for (const r of this.explain(prev.argVarIds[i], app.argVarIds[i])) crs.add(r);
            }
            q.push([prev.varId, app.varId, Array.from(crs)]);
          }
        } else sigMap.set(sig, app);
      }
    }
  }
}

interface FlatAtom { litId: number; op: '=' | '<' | '<='; expr: LinExpr; leftVar?: number; rightVar?: number; }
interface ActiveAssertion { label: string; formula: Formula; }

function collectVarSorts(formula: Formula, out: Map<string, Sort>): void {
  const walkT = (t: Term) => {
    switch (t.kind) {
      case 'const': break;
      case 'var': {
        const prev = out.get(t.name);
        if (prev && prev !== t.sort) throw new Error(`Conflicting sort for variable '${t.name}': ${prev} vs ${t.sort}`);
        out.set(t.name, t.sort);
        break;
      }
      case 'add': t.args.forEach(walkT); break;
      case 'sub': walkT(t.left); walkT(t.right); break;
      case 'neg': case 'scale': case 'div_k': case 'mod_k': case 'to_int': walkT(t.arg); break;
      case 'app': t.args.forEach(walkT); break;
      case 'ite': walkF(t.cond); walkT(t.then); walkT(t.else); break;
    }
  };
  const walkF = (f: Formula) => {
    switch (f.kind) {
      case 'bool': case 'bvar': break;
      case 'not': walkF(f.arg); break;
      case 'and': case 'or': f.args.forEach(walkF); break;
      case 'implies': case 'iff': walkF(f.left); walkF(f.right); break;
      case 'is_int': walkT(f.arg); break;
      case 'cmp': walkT(f.left); walkT(f.right); break;
      case 'b_ite': walkF(f.cond); walkF(f.then); walkF(f.else); break;
    }
  };
  walkF(formula);
}

function isPureLraOnlyReal(f: Formula): boolean {
  if (f.kind !== 'cmp' || f.op === '!=') return false;
  const okT = (t: Term): boolean => {
    if (t.kind === 'const') return true;
    if (t.kind === 'var') return t.sort === 'real';
    if (t.kind === 'add') return t.args.every(okT);
    if (t.kind === 'sub') return okT(t.left) && okT(t.right);
    if (t.kind === 'neg' || t.kind === 'scale') return okT(t.arg);
    return false;
  };
  return okT(f.left) && okT(f.right);
}

export class UfliraSolver {
  private assertions: ActiveAssertion[] = [];
  private activeLabels = new Set<string>();
  private varSorts = new Map<string, Sort>();
  private frames: Array<{ count: number; labels: Set<string>; sorts: Map<string, Sort> }> = [];

  push(): void {
    this.frames.push({ count: this.assertions.length, labels: new Set(this.activeLabels), sorts: new Map(this.varSorts) });
  }
  pop(): void {
    if (this.frames.length === 0) throw new Error('Empty frame stack');
    const f = this.frames.pop()!;
    this.assertions.length = f.count;
    this.activeLabels = f.labels;
    this.varSorts = f.sorts;
  }
  assert(label: string, formula: Formula): void {
    if (this.activeLabels.has(label)) throw new Error(`Duplicate label: ${label}`);
    const tmp = new Map(this.varSorts);
    collectVarSorts(formula, tmp);
    this.varSorts = tmp;
    this.activeLabels.add(label);
    this.assertions.push({ label, formula });
  }
  check(): CheckResult { return this.solveSet(this.assertions); }
  checkWithAssumptions(assumptions: Array<{ label: string; formula: Formula }>): CheckResult {
    const seen = new Set(this.activeLabels);
    const tmpSorts = new Map(this.varSorts);
    for (const a of assumptions) {
      if (seen.has(a.label)) throw new Error(`Duplicate label: ${a.label}`);
      seen.add(a.label);
      collectVarSorts(a.formula, tmpSorts);
    }
    return this.solveSet([...this.assertions, ...assumptions]);
  }

  private solveSet(list: ActiveAssertion[]): CheckResult {
    if (list.length === 0) return { status: 'sat', model: { bools: {}, nums: {}, fns: {} } };
    if (list.every((a) => isPureLraOnlyReal(a.formula))) return this.solvePureLra(list);

    const res = this.solveUfliraCore(list);
    if (res.status === 'sat') return res;

    let coreList = list.filter((a) => res.core.includes(a.label));
    if (coreList.length <= 40) {
      for (let i = coreList.length - 1; i >= 0; i--) {
        const cand = [...coreList.slice(0, i), ...coreList.slice(i + 1)];
        if (this.solveUfliraCore(cand).status === 'unsat') coreList = cand;
      }
    }
    return { status: 'unsat', core: coreList.map((a) => a.label) };
  }

  private solvePureLra(list: ActiveAssertion[]): CheckResult {
    const varMap = new Map<string, number>();
    const varNames: string[] = [];
    const evalT = (t: Term): LinExpr => {
      switch (t.kind) {
        case 'const': return linConst(rat(t.value.num, t.value.den));
        case 'var': {
          let id = varMap.get(t.name);
          if (id === undefined) { id = varNames.length; varNames.push(t.name); varMap.set(t.name, id); }
          return linVar(id);
        }
        case 'add': { let acc = linConst(ZERO); for (const a of t.args) acc = linAdd(acc, evalT(a)); return acc; }
        case 'sub': return linAdd(evalT(t.left), evalT(t.right), NEG_ONE);
        case 'neg': return linScale(NEG_ONE, evalT(t.arg));
        case 'scale': return linScale(rat(t.k.num, t.k.den), evalT(t.arg));
        default: throw new Error('Non-LRA term');
      }
    };
    const parsed = list.map((a) => {
      const f = a.formula as Extract<Formula, { kind: 'cmp' }>;
      return { label: a.label, op: f.op as '=' | '<' | '<=' | '>' | '>=', expr: linAdd(evalT(f.left), evalT(f.right), NEG_ONE) };
    });
    const sx = new ExactSimplex(varNames.length);
    const cidInfo: Array<{ idx: number; sign: Rat }> = [];
    const newCid = (idx: number, sign: Rat) => { cidInfo.push({ idx, sign }); return cidInfo.length - 1; };
    const buildFarkas = (raw: Map<number, Rat>) => {
      const mults = new Map<string, Rat>();
      for (const [cid, m] of raw) {
        if (rIsZero(m)) continue;
        const { idx, sign } = cidInfo[cid];
        const lbl = parsed[idx].label;
        const nv = rAdd(mults.get(lbl) ?? ZERO, rMul(m, sign));
        if (rIsZero(nv)) mults.delete(lbl); else mults.set(lbl, nv);
      }
      const multipliers: Record<string, Rat> = {};
      const core: string[] = [];
      for (const [lbl, m] of mults) { multipliers[lbl] = m; core.push(lbl); }
      return { core, farkas: { multipliers } };
    };
    const allCons: Array<{ expr: LinExpr }> = [];
    for (let i = 0; i < parsed.length; i++) {
      const p = parsed[i];
      if (p.op === '<=' || p.op === '<') {
        const r = sx.addLe(newCid(i, ONE), p.expr, p.op === '<');
        if (!r.ok) return { status: 'unsat', ...buildFarkas(r.farkas) };
        allCons.push({ expr: p.expr });
      } else if (p.op === '>=' || p.op === '>') {
        const ne = linScale(NEG_ONE, p.expr);
        const r = sx.addLe(newCid(i, ONE), ne, p.op === '>');
        if (!r.ok) return { status: 'unsat', ...buildFarkas(r.farkas) };
        allCons.push({ expr: ne });
      } else {
        const r = sx.addEq(newCid(i, ONE), newCid(i, NEG_ONE), p.expr);
        if (!r.ok) return { status: 'unsat', ...buildFarkas(r.farkas) };
        allCons.push({ expr: p.expr }, { expr: linScale(NEG_ONE, p.expr) });
      }
    }
    const sres = sx.solve();
    if (!sres.sat) return { status: 'unsat', ...buildFarkas(sres.farkas) };
    const concrete = concretizeInfModel(varNames.length, sres.values, allCons, [], new Set());
    const nums: Record<string, Rat> = {};
    for (let i = 0; i < varNames.length; i++) nums[varNames[i]] = concrete[i];
    return { status: 'sat', model: { bools: {}, nums, fns: {} } };
  }

  private solveUfliraCore(list: ActiveAssertion[]): CheckResult {
    let nextLit = 1;
    const newLit = () => nextLit++;
    const boolVarToLit = new Map<string, number>();
    const varNames: string[] = [];
    const varToId = new Map<string, number>();
    const intVarSet = new Set<number>();

    const newNumVar = (isInt: boolean, name?: string) => {
      const id = varNames.length;
      varNames.push(name ?? `__p${id}`);
      if (isInt) intVarSet.add(id);
      return id;
    };
    const getNumVar = (name: string, sort: Sort) => {
      let id = varToId.get(name);
      if (id === undefined) { id = newNumVar(sort === 'int', name); varToId.set(name, id); }
      return id;
    };

    const clauses: number[][] = [];
    const atoms: FlatAtom[] = [];
    const apps: AppDef[] = [];
    const appBySig = new Map<string, AppDef>();
    const sharedVars = new Set<number>();
    const constProxy = new Map<string, number>();
    const constDefs: Array<{ varId: number; value: Rat }> = [];

    const getConstProxy = (val: Rat): number => {
      const k = rStr(val);
      let id = constProxy.get(k);
      if (id === undefined) {
        id = newNumVar(rIsInt(val), `__c${k}`);
        constProxy.set(k, id);
        constDefs.push({ varId: id, value: val });
        sharedVars.add(id);
      }
      return id;
    };

    const regAtom = (op: '=' | '<' | '<=', expr: LinExpr, leftVar?: number, rightVar?: number): number => {
      const litId = newLit();
      atoms.push({ litId, op, expr, leftVar, rightVar });
      return litId;
    };

    const makeIsIntLit = (le: LinExpr): number => {
      const k = newNumVar(true);
      const eqLit = regAtom('=', linAdd(linVar(k), le, NEG_ONE));
      const m = newNumVar(true);
      const lt1 = regAtom('<', linAdd(linVar(m), le, NEG_ONE));
      const lt2 = regAtom('<', linAdd(le, linAdd(linVar(m), linConst(ONE)), NEG_ONE));
      const b = newLit();
      clauses.push([-b, eqLit]);
      clauses.push([b, lt1]);
      clauses.push([b, lt2]);
      return b;
    };

    const flatT = (t: Term): LinExpr => {
      switch (t.kind) {
        case 'const': return linConst(rat(t.value.num, t.value.den));
        case 'var': return linVar(getNumVar(t.name, t.sort));
        case 'add': { let acc = linConst(ZERO); for (const a of t.args) acc = linAdd(acc, flatT(a)); return acc; }
        case 'sub': return linAdd(flatT(t.left), flatT(t.right), NEG_ONE);
        case 'neg': return linScale(NEG_ONE, flatT(t.arg));
        case 'scale': return linScale(rat(t.k.num, t.k.den), flatT(t.arg));
        case 'to_int': {
          const ae = flatT(t.arg);
          const k = newNumVar(true);
          clauses.push([regAtom('<=', linAdd(linVar(k), ae, NEG_ONE))]);
          clauses.push([regAtom('<', linAdd(ae, linAdd(linVar(k), linConst(ONE)), NEG_ONE))]);
          return linVar(k);
        }
        case 'div_k':
        case 'mod_k': {
          if (t.d === 0n) throw new Error('Division by zero in div_k/mod_k');
          const ae = flatT(t.arg);
          const absD = absBig(t.d);
          const nVar = newNumVar(true);
          const qVar = newNumVar(true);
          const rVar = newNumVar(true);
          clauses.push([regAtom('=', linAdd(ae, linVar(nVar), NEG_ONE))]);
          const rhs = linAdd(linScale(rat(t.d), linVar(qVar)), linVar(rVar));
          clauses.push([regAtom('=', linAdd(linVar(nVar), rhs, NEG_ONE))]);
          clauses.push([regAtom('<=', linScale(NEG_ONE, linVar(rVar)))]);
          clauses.push([regAtom('<', linAdd(linVar(rVar), linConst(rat(absD)), NEG_ONE))]);
          return linVar(t.kind === 'div_k' ? qVar : rVar);
        }
        case 'app': {
          const argIds: number[] = [];
          for (const a of t.args) {
            const le = flatT(a);
            if (le.coeffs.size === 0) {
              argIds.push(getConstProxy(le.constant));
            } else if (le.coeffs.size === 1 && rIsZero(le.constant) && rEq(Array.from(le.coeffs.values())[0], ONE)) {
              const vid = Array.from(le.coeffs.keys())[0];
              sharedVars.add(vid);
              argIds.push(vid);
            } else {
              const pv = newNumVar(false);
              sharedVars.add(pv);
              clauses.push([regAtom('=', linAdd(linVar(pv), le, NEG_ONE))]);
              argIds.push(pv);
            }
          }
          const sig = `${t.fn}(${argIds.join(',')})`;
          let app = appBySig.get(sig);
          if (!app) {
            const vid = newNumVar(false);
            sharedVars.add(vid);
            app = { varId: vid, fn: t.fn, argVarIds: argIds };
            appBySig.set(sig, app);
            apps.push(app);
          }
          return linVar(app.varId);
        }
        case 'ite': {
          const cLit = flatF(t.cond);
          const te = flatT(t.then), ee = flatT(t.else);
          const pv = newNumVar(false);
          sharedVars.add(pv);
          clauses.push([-cLit, regAtom('=', linAdd(linVar(pv), te, NEG_ONE))]);
          clauses.push([cLit, regAtom('=', linAdd(linVar(pv), ee, NEG_ONE))]);
          return linVar(pv);
        }
      }
    };

    const flatF = (f: Formula): number => {
      switch (f.kind) {
        case 'bool': { const l = newLit(); clauses.push([f.value ? l : -l]); return l; }
        case 'bvar': {
          let l = boolVarToLit.get(f.name);
          if (l === undefined) { l = newLit(); boolVarToLit.set(f.name, l); }
          return l;
        }
        case 'not': return -flatF(f.arg);
        case 'and': {
          if (f.args.length === 0) { const l = newLit(); clauses.push([l]); return l; }
          const cs = f.args.map(flatF); const l = newLit();
          for (const c of cs) clauses.push([-l, c]);
          clauses.push([l, ...cs.map((c) => -c)]);
          return l;
        }
        case 'or': {
          if (f.args.length === 0) { const l = newLit(); clauses.push([-l]); return l; }
          const cs = f.args.map(flatF); const l = newLit();
          clauses.push([-l, ...cs]);
          for (const c of cs) clauses.push([l, -c]);
          return l;
        }
        case 'implies': {
          const a = flatF(f.left), b = flatF(f.right), l = newLit();
          clauses.push([-l, -a, b], [l, a], [l, -b]);
          return l;
        }
        case 'iff': {
          const a = flatF(f.left), b = flatF(f.right), l = newLit();
          clauses.push([-l, -a, b], [-l, a, -b], [l, -a, -b], [l, a, b]);
          return l;
        }
        case 'b_ite': {
          const c = flatF(f.cond), t = flatF(f.then), e = flatF(f.else), l = newLit();
          clauses.push([-l, -c, t], [-l, c, e], [l, -c, -t], [l, c, -e]);
          return l;
        }
        case 'is_int': return makeIsIntLit(flatT(f.arg));
        case 'cmp': {
          const le = flatT(f.left), re = flatT(f.right);
          const diff = linAdd(le, re, NEG_ONE);
          const singleVar = (e: LinExpr): number | undefined => {
            if (e.coeffs.size === 1 && rIsZero(e.constant)) {
              const [[v, c]] = Array.from(e.coeffs.entries());
              if (rEq(c, ONE)) return v;
            }
            if (e.coeffs.size === 0) return getConstProxy(e.constant);
            return undefined;
          };
          const lv = f.op === '=' || f.op === '!=' ? singleVar(le) : undefined;
          const rv = f.op === '=' || f.op === '!=' ? singleVar(re) : undefined;
          if (f.op === '=') {
            if (lv !== undefined && rv !== undefined) { sharedVars.add(lv); sharedVars.add(rv); }
            return regAtom('=', diff, lv, rv);
          }
          if (f.op === '!=') {
            if (lv !== undefined && rv !== undefined) { sharedVars.add(lv); sharedVars.add(rv); }
            return -regAtom('=', diff, lv, rv);
          }
          if (f.op === '<') return regAtom('<', diff);
          if (f.op === '<=') return regAtom('<=', diff);
          if (f.op === '>') return -regAtom('<=', diff);
          return -regAtom('<', diff);
        }
      }
    };

    for (const a of list) clauses.push([flatF(a.formula)]);
    for (const cv of constDefs) clauses.push([regAtom('=', linAdd(linVar(cv.varId), linConst(cv.value), NEG_ONE))]);

    const sharedList = Array.from(sharedVars);
    const numBoolVars = nextLit - 1;
    const learned: number[][] = [];

    const checkTheory = (assign: Int8Array): { ok: true; model: Model } | { ok: false; block: number[] } => {
      const baseEqs: Array<{ lit: number; expr: LinExpr; lv?: number; rv?: number }> = [];
      const baseIneqs: Array<{ lit: number; expr: LinExpr; strict: boolean }> = [];
      const diseqs: Array<{ lit: number; expr: LinExpr; lv?: number; rv?: number }> = [];

      for (const atom of atoms) {
        const val = assign[atom.litId];
        if (val === 0) continue;
        if (atom.op === '=') {
          if (val === 1) baseEqs.push({ lit: atom.litId, expr: atom.expr, lv: atom.leftVar, rv: atom.rightVar });
          else diseqs.push({ lit: -atom.litId, expr: atom.expr, lv: atom.leftVar, rv: atom.rightVar });
        } else if (atom.op === '<') {
          if (val === 1) baseIneqs.push({ lit: atom.litId, expr: atom.expr, strict: true });
          else baseIneqs.push({ lit: -atom.litId, expr: linScale(NEG_ONE, atom.expr), strict: false });
        } else {
          if (val === 1) baseIneqs.push({ lit: atom.litId, expr: atom.expr, strict: false });
          else baseIneqs.push({ lit: -atom.litId, expr: linScale(NEG_ONE, atom.expr), strict: true });
        }
      }

      const allActiveBlock = () =>
        Array.from(new Set([...baseEqs.map((x) => -x.lit), ...baseIneqs.map((x) => -x.lit), ...diseqs.map((x) => -x.lit)]));

      type ExtraBound = { expr: LinExpr; strict: boolean; isEq?: boolean; mergePair?: [number, number] };

      const tightenAndExtractEqs = (
        ineqs: Array<{ expr: LinExpr; strict: boolean; reason: number[] }>
      ): {
        unsat: boolean;
        reasons: number[];
        tightened: Array<{ expr: LinExpr; reason: number[] }>;
        implicitEqs: Array<{ expr: LinExpr; reason: number[] }>;
      } => {
        const ubMap = new Map<string, { coeffs: Array<[number, bigint]>; ub: bigint; reason: number[] }>();
        const tightened: Array<{ expr: LinExpr; reason: number[] }> = [];
        const implicitEqs: Array<{ expr: LinExpr; reason: number[] }> = [];
        const dirKey = (pairs: Array<[number, bigint]>, neg: boolean): string =>
          pairs.map(([v, c]) => `${v}:${neg ? -c : c}`).join(',');

        for (const iq of ineqs) {
          if (iq.expr.coeffs.size === 0) continue;
          let allInt = true;
          for (const v of iq.expr.coeffs.keys()) {
            if (!intVarSet.has(v)) { allInt = false; break; }
          }
          if (!allInt) continue;

          let L = 1n;
          for (const c of iq.expr.coeffs.values()) L = lcmBig(L, c.den);
          const pairs: Array<[number, bigint]> = [];
          let g = 0n;
          for (const [v, c] of iq.expr.coeffs) {
            const iv = c.num * (L / c.den);
            if (iv !== 0n) { pairs.push([v, iv]); g = gcdBig(g, iv); }
          }
          if (pairs.length === 0 || g === 0n) continue;
          pairs.sort((a, b) => a[0] - b[0]);
          const normPairs: Array<[number, bigint]> = pairs.map(([v, c]) => [v, c / g]);

          const rhsRat = rDiv(rMul(rat(-L), iq.expr.constant), rat(g));
          const ub = !iq.strict
            ? floorDiv(rhsRat.num, rhsRat.den)
            : ceilDiv(rhsRat.num, rhsRat.den) - 1n;

          const tc = new Map<number, Rat>();
          for (const [v, c] of normPairs) tc.set(v, rat(c));
          const tExpr: LinExpr = { coeffs: tc, constant: rat(-ub) };
          tightened.push({ expr: tExpr, reason: iq.reason });

          const k = dirKey(normPairs, false);
          const nk = dirKey(normPairs, true);
          const prev = ubMap.get(k);
          if (!prev || ub < prev.ub) {
            ubMap.set(k, { coeffs: normPairs, ub, reason: iq.reason });
          }
          const cur = ubMap.get(k)!;
          const opp = ubMap.get(nk);
          if (opp) {
            const sumB = cur.ub + opp.ub;
            if (sumB < 0n) {
              return { unsat: true, reasons: Array.from(new Set([...cur.reason, ...opp.reason])), tightened, implicitEqs };
            }
            if (sumB === 0n) {
              const eqc = new Map<number, Rat>();
              for (const [v, c] of cur.coeffs) eqc.set(v, rat(c));
              implicitEqs.push({ expr: { coeffs: eqc, constant: rat(-cur.ub) }, reason: Array.from(new Set([...cur.reason, ...opp.reason])) });
            }
          }
        }
        return { unsat: false, reasons: [], tightened, implicitEqs };
      };

      const bnb = (extras: ExtraBound[], depth: number): { ok: true; model: Model } | { ok: false; block?: number[] } => {
        if (depth > 80) return { ok: false };

        const cc = new CongruenceClosure(varNames.length, apps);
        for (const eq of baseEqs) if (eq.lv !== undefined && eq.rv !== undefined) cc.merge(eq.lv, eq.rv, [eq.lit]);
        for (const ex of extras) if (ex.mergePair) cc.merge(ex.mergePair[0], ex.mergePair[1], []);

        const allIneqsForTighten = [
          ...baseIneqs.map((iq) => ({ expr: iq.expr, strict: iq.strict, reason: [iq.lit] })),
          ...extras.filter((e) => !e.isEq).map((e) => ({ expr: e.expr, strict: e.strict, reason: [] as number[] })),
        ];
        const tightRes = tightenAndExtractEqs(allIneqsForTighten);
        if (tightRes.unsat) {
          return { ok: false, block: extras.length === 0 ? tightRes.reasons.map((l) => -l) : undefined };
        }

        const eqForHnf: Array<{ expr: LinExpr; reason: number[] }> = [
          ...baseEqs.map((e) => ({ expr: e.expr, reason: [e.lit] })),
          ...extras.filter((e) => e.isEq).map((e) => ({ expr: e.expr, reason: [] })),
          ...tightRes.implicitEqs,
        ];
        const lraExtras: Array<{ u: number; v: number; reasons: number[] }> = [];
        const seenE2L = new Set<string>();
        const seenL2E = new Set<string>();

        const runSimplex = () => {
          const sx = new ExactSimplex(varNames.length);
          const idR: number[][] = [];
          const nid = (rs: number[]) => { idR.push(rs); return idR.length - 1; };
          const exp = (rids: number[]) => Array.from(new Set(rids.flatMap((r) => idR[r])));
          const allCons: Array<{ expr: LinExpr }> = [];
          for (const eq of baseEqs) {
            const r = sx.addEq(nid([eq.lit]), nid([eq.lit]), eq.expr);
            if (!r.ok) return { ok: false as const, block: exp(r.reasons).map((l) => -l), sx, allCons };
            allCons.push({ expr: eq.expr }, { expr: linScale(NEG_ONE, eq.expr) });
          }
          for (const iq of baseIneqs) {
            const r = sx.addLe(nid([iq.lit]), iq.expr, iq.strict);
            if (!r.ok) return { ok: false as const, block: exp(r.reasons).map((l) => -l), sx, allCons };
            allCons.push({ expr: iq.expr });
          }
          for (const tq of tightRes.tightened) {
            const r = sx.addLe(nid(tq.reason), tq.expr, false);
            if (!r.ok) return { ok: false as const, block: exp(r.reasons).map((l) => -l), sx, allCons };
            allCons.push({ expr: tq.expr });
          }
          for (const ex of lraExtras) {
            const d = linAdd(linVar(ex.u), linVar(ex.v), NEG_ONE);
            const r = sx.addEq(nid(ex.reasons), nid(ex.reasons), d);
            if (!r.ok) return { ok: false as const, block: exp(r.reasons).map((l) => -l), sx, allCons };
            allCons.push({ expr: d }, { expr: linScale(NEG_ONE, d) });
          }
          for (const ex of extras) {
            if (ex.isEq) {
              const r = sx.addEq(nid([]), nid([]), ex.expr);
              if (!r.ok) return { ok: false as const, block: [] as number[], sx, allCons };
              allCons.push({ expr: ex.expr }, { expr: linScale(NEG_ONE, ex.expr) });
            } else {
              const r = sx.addLe(nid([]), ex.expr, ex.strict);
              if (!r.ok) return { ok: false as const, block: [] as number[], sx, allCons };
              allCons.push({ expr: ex.expr });
            }
          }
          const sr = sx.solve();
          if (!sr.sat) {
            const rs = exp(sr.reasons);
            return { ok: false as const, block: extras.length === 0 ? rs.map((l) => -l) : [], sx, allCons };
          }
          return { ok: true as const, values: sr.values, sx, allCons };
        };

        const hnf = checkIntEqualitiesFeasible(eqForHnf, intVarSet);
        if (!hnf.feasible) {
          return { ok: false, block: extras.length === 0 ? hnf.reasons.map((l) => -l) : undefined };
        }

        let lastLr: { values: Map<number, InfRat>; sx: ExactSimplex; allCons: Array<{ expr: LinExpr }> };
        while (true) {
          for (const dq of diseqs) {
            if (dq.lv !== undefined && dq.rv !== undefined && cc.find(dq.lv) === cc.find(dq.rv)) {
              return { ok: false, block: extras.length === 0 ? [...cc.explain(dq.lv, dq.rv).map((l) => -l), -dq.lit] : undefined };
            }
          }
          let pushed = false;
          for (let i = 0; i < sharedList.length; i++) {
            for (let j = i + 1; j < sharedList.length; j++) {
              const u = sharedList[i], v = sharedList[j];
              if (cc.find(u) === cc.find(v)) {
                const k = `${u},${v}`;
                if (!seenE2L.has(k)) {
                  seenE2L.add(k);
                  lraExtras.push({ u, v, reasons: cc.explain(u, v) });
                  eqForHnf.push({ expr: linAdd(linVar(u), linVar(v), NEG_ONE), reason: cc.explain(u, v) });
                  pushed = true;
                }
              }
            }
          }
          if (pushed) {
            const h2 = checkIntEqualitiesFeasible(eqForHnf, intVarSet);
            if (!h2.feasible) return { ok: false, block: extras.length === 0 ? h2.reasons.map((l) => -l) : undefined };
          }
          const lr = runSimplex();
          if (!lr.ok) return { ok: false, block: extras.length === 0 ? lr.block : undefined };
          lastLr = lr;

          const isEntailedZero = (expr: LinExpr): boolean => {
            const test = (e: LinExpr) => {
              const sx = new ExactSimplex(varNames.length);
              let id = 0;
              for (const eq of baseEqs) if (!sx.addEq(id++, id++, eq.expr).ok) return false;
              for (const iq of baseIneqs) if (!sx.addLe(id++, iq.expr, iq.strict).ok) return false;
              for (const ex of lraExtras) if (!sx.addEq(id++, id++, linAdd(linVar(ex.u), linVar(ex.v), NEG_ONE)).ok) return false;
              for (const ex of extras) {
                if (ex.isEq) { if (!sx.addEq(id++, id++, ex.expr).ok) return false; }
                else { if (!sx.addLe(id++, ex.expr, ex.strict).ok) return false; }
              }
              if (!sx.addLe(id++, e, true).ok) return false;
              return !sx.solve().sat;
            };
            return test(expr) && test(linScale(NEG_ONE, expr));
          };

          let gotNew = false;
          for (let i = 0; i < sharedList.length; i++) {
            for (let j = i + 1; j < sharedList.length; j++) {
              const u = sharedList[i], v = sharedList[j];
              if (cc.find(u) === cc.find(v)) continue;
              const iu = lr.values.get(u) ?? INF_ZERO, iv = lr.values.get(v) ?? INF_ZERO;
              if (rEq(iu.q, iv.q) && rEq(iu.e, iv.e)) {
                const k = `${u},${v}`;
                if (seenL2E.has(k)) continue;
                const d = linAdd(linVar(u), linVar(v), NEG_ONE);
                if (isEntailedZero(d)) {
                  seenL2E.add(k);
                  cc.merge(u, v, []);
                  eqForHnf.push({ expr: d, reason: [] });
                  gotNew = true;
                }
              }
            }
          }
          if (pushed || gotNew) continue;
          break;
        }

        const intLb = new Map<number, bigint>();
        const intUb = new Map<number, bigint>();
        const recordBound = (expr: LinExpr, strict: boolean, isEq: boolean) => {
          if (expr.coeffs.size !== 1) return;
          const [[v, c]] = Array.from(expr.coeffs.entries());
          if (!intVarSet.has(v) || rIsZero(c)) return;
          const rhs = rDiv(rNeg(expr.constant), c);
          if (isEq) {
            if (!rIsInt(rhs)) return;
            const iv = rhs.num;
            if (!intLb.has(v) || iv > intLb.get(v)!) intLb.set(v, iv);
            if (!intUb.has(v) || iv < intUb.get(v)!) intUb.set(v, iv);
          } else if (c.num > 0n) {
            const u = strict ? ceilDiv(rhs.num, rhs.den) - 1n : floorDiv(rhs.num, rhs.den);
            if (!intUb.has(v) || u < intUb.get(v)!) intUb.set(v, u);
          } else {
            const l = strict ? floorDiv(rhs.num, rhs.den) + 1n : ceilDiv(rhs.num, rhs.den);
            if (!intLb.has(v) || l > intLb.get(v)!) intLb.set(v, l);
          }
        };
        for (const eq of baseEqs) recordBound(eq.expr, false, true);
        for (const iq of baseIneqs) recordBound(iq.expr, iq.strict, false);
        for (const tq of tightRes.tightened) recordBound(tq.expr, false, false);
        for (const ex of extras) recordBound(ex.expr, ex.strict, !!ex.isEq);
        for (const eq of tightRes.implicitEqs) recordBound(eq.expr, false, true);

        for (const v of intVarSet) {
          const l = intLb.get(v), u = intUb.get(v);
          if (l !== undefined && u !== undefined && l > u) return { ok: false };
        }

        let fracIntVar = -1;
        let fracFloor = 0n;
        let bestFracSpan: bigint | null = null;
        let anyUnboundedFrac = -1;
        let anyUnboundedFloor = 0n;

        for (const v of intVarSet) {
          const iv = lastLr.values.get(v) ?? INF_ZERO;
          if (!rIsInt(iv.q) || !rIsZero(iv.e)) {
            const fl = rIsInt(iv.q) && iv.e.num < 0n ? iv.q.num - 1n : rFloor(iv.q);
            const l = intLb.get(v), u = intUb.get(v);
            if (l !== undefined && u !== undefined) {
              const span = u - l;
              if (bestFracSpan === null || span < bestFracSpan) {
                bestFracSpan = span;
                fracIntVar = v;
                fracFloor = fl;
              }
            } else if (anyUnboundedFrac === -1) {
              anyUnboundedFrac = v;
              anyUnboundedFloor = fl;
            }
          }
        }
        if (fracIntVar === -1 && anyUnboundedFrac !== -1) {
          let bestBVar = -1;
          let bestBSpan: bigint | null = null;
          for (const v of intVarSet) {
            const l = intLb.get(v), u = intUb.get(v);
            if (l === undefined || u === undefined || l >= u) continue;
            const span = u - l;
            const isShared = sharedVars.has(v);
            const bestIsShared = bestBVar !== -1 && sharedVars.has(bestBVar);
            if (
              bestBVar === -1 ||
              (isShared && !bestIsShared) ||
              (isShared === bestIsShared && span < bestBSpan!)
            ) {
              bestBVar = v;
              bestBSpan = span;
            }
          }
          if (bestBVar !== -1) {
            const l = intLb.get(bestBVar)!, u = intUb.get(bestBVar)!;
            const mid = floorDiv(l + u, 2n);
            const r1 = bnb([...extras, { expr: linAdd(linVar(bestBVar), linConst(rat(-mid)), ONE), strict: false }], depth + 1);
            if (r1.ok) return r1;
            const r2 = bnb([...extras, { expr: linAdd(linConst(rat(mid + 1n)), linVar(bestBVar), NEG_ONE), strict: false }], depth + 1);
            return r2.ok ? r2 : { ok: false };
          }
          fracIntVar = anyUnboundedFrac;
          fracFloor = anyUnboundedFloor;
        }
        if (fracIntVar !== -1) {
          const r1 = bnb([...extras, { expr: linAdd(linVar(fracIntVar), linConst(rat(-fracFloor)), ONE), strict: false }], depth + 1);
          if (r1.ok) return r1;
          const r2 = bnb([...extras, { expr: linAdd(linConst(rat(fracFloor + 1n)), linVar(fracIntVar), NEG_ONE), strict: false }], depth + 1);
          if (r2.ok) return r2;
          return { ok: false };
        }

        for (const dq of diseqs) {
          let qS = dq.expr.constant, eS = ZERO;
          for (const [v, c] of dq.expr.coeffs) {
            const iv = lastLr.values.get(v) ?? INF_ZERO;
            qS = rAdd(qS, rMul(c, iv.q));
            eS = rAdd(eS, rMul(c, iv.e));
          }
          if (rIsZero(qS) && rIsZero(eS)) {
            const r1 = bnb([...extras, { expr: dq.expr, strict: true }], depth + 1);
            if (r1.ok) return r1;
            const r2 = bnb([...extras, { expr: linScale(NEG_ONE, dq.expr), strict: true }], depth + 1);
            return r2.ok ? r2 : { ok: false };
          }
        }

        for (let i = 0; i < sharedList.length; i++) {
          for (let j = i + 1; j < sharedList.length; j++) {
            const u = sharedList[i], v = sharedList[j];
            if (cc.find(u) === cc.find(v)) continue;
            const iu = lastLr.values.get(u) ?? INF_ZERO, iv = lastLr.values.get(v) ?? INF_ZERO;
            if (rEq(iu.q, iv.q) && rEq(iu.e, iv.e)) {
              const d = linAdd(linVar(u), linVar(v), NEG_ONE);
              const rEqTry = bnb([...extras, { expr: d, strict: false, isEq: true, mergePair: [u, v] }], depth + 1);
              if (rEqTry.ok) return rEqTry;
              const r1 = bnb([...extras, { expr: d, strict: true }], depth + 1);
              if (r1.ok) return r1;
              const r2 = bnb([...extras, { expr: linScale(NEG_ONE, d), strict: true }], depth + 1);
              return r2.ok ? r2 : { ok: false };
            }
          }
        }

        const extraDiseqs: Array<[number, number]> = [];
        for (let i = 0; i < sharedList.length; i++) {
          for (let j = i + 1; j < sharedList.length; j++) {
            const u = sharedList[i], v = sharedList[j];
            if (cc.find(u) !== cc.find(v)) extraDiseqs.push([u, v]);
          }
        }
        const concrete = concretizeInfModel(varNames.length, lastLr.values, lastLr.allCons, extraDiseqs, intVarSet);
        for (const dq of diseqs) {
          let sum = dq.expr.constant;
          for (const [v, c] of dq.expr.coeffs) sum = rAdd(sum, rMul(c, concrete[v]));
          if (rIsZero(sum)) {
            const r1 = bnb([...extras, { expr: dq.expr, strict: true }], depth + 1);
            if (r1.ok) return r1;
            const r2 = bnb([...extras, { expr: linScale(NEG_ONE, dq.expr), strict: true }], depth + 1);
            return r2.ok ? r2 : { ok: false };
          }
        }

        const bools: Record<string, boolean> = {};
        for (const [name, lit] of boolVarToLit) bools[name] = assign[lit] === 1;
        const nums: Record<string, Rat> = {};
        for (const [name, id] of varToId) nums[name] = concrete[id];
        const fns: Record<string, Rat> = {};
        for (const app of apps) fns[`${app.fn}(${app.argVarIds.map((vid) => rStr(concrete[vid])).join(',')})`] = concrete[app.varId];
        return { ok: true, model: { bools, nums, fns } };
      };

      const res = bnb([], 0);
      if (res.ok) return res;
      return { ok: false, block: res.block && res.block.length > 0 ? res.block : allActiveBlock() };
    };

    const unitPropagate = (assign: Int8Array, allClauses: number[][]): boolean => {
      let changed = true;
      while (changed) {
        changed = false;
        for (const cl of allClauses) {
          let sat = false, un = 0, last = 0;
          for (const lit of cl) {
            const val = assign[Math.abs(lit)];
            if ((lit > 0 && val === 1) || (lit < 0 && val === -1)) { sat = true; break; }
            if (val === 0) { un++; last = lit; }
          }
          if (sat) continue;
          if (un === 0) return false;
          if (un === 1) { assign[Math.abs(last)] = last > 0 ? 1 : -1; changed = true; }
        }
      }
      return true;
    };

    while (true) {
      let foundConflict = false;
      let modelResult: Model | null = null;
      const allClauses = [...clauses, ...learned];
      const satSearch = (st: Int8Array): boolean => {
        if (!unitPropagate(st, allClauses)) return false;
        let pick = 0;
        for (let v = 1; v <= numBoolVars; v++) if (st[v] === 0) { pick = v; break; }
        if (pick === 0) {
          const tr = checkTheory(st);
          if (tr.ok) { modelResult = tr.model; return true; }
          const blk = Array.from(new Set(tr.block.filter((l) => l !== 0)));
          if (blk.length > 0) learned.push(blk);
          foundConflict = true;
          return false;
        }
        const b1 = st.slice(); b1[pick] = 1;
        if (satSearch(b1)) return true;
        if (foundConflict) return false;
        const b2 = st.slice(); b2[pick] = -1;
        return satSearch(b2);
      };
      const ok = satSearch(new Int8Array(numBoolVars + 1));
      if (ok && modelResult) return { status: 'sat', model: modelResult };
      if (!foundConflict) return { status: 'unsat', core: list.map((a) => a.label) };
    }
  }
}

void ceilDiv;
void rFrac;
