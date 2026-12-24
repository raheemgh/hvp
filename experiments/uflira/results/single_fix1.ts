export interface Rat { readonly num: bigint; readonly den: bigint }
function bgcd(a: bigint, b: bigint): bigint { a = a < 0n ? -a : a; b = b < 0n ? -b : b; while (b) { const t = a % b; a = b; b = t; } return a; }
export function rat(num: bigint, den: bigint = 1n): Rat { if (den === 0n) throw new Error('den 0'); if (num === 0n) return { num: 0n, den: 1n }; if (den < 0n) { num = -num; den = -den; } const g = bgcd(num, den); return { num: num / g, den: den / g }; }
const R0: Rat = { num: 0n, den: 1n }, R1: Rat = { num: 1n, den: 1n };
const rAdd = (a: Rat, b: Rat) => rat(a.num * b.den + b.num * a.den, a.den * b.den);
const rSub = (a: Rat, b: Rat) => rat(a.num * b.den - b.num * a.den, a.den * b.den);
const rMul = (a: Rat, b: Rat) => rat(a.num * b.num, a.den * b.den);
const rNeg = (a: Rat) => rat(-a.num, a.den);
const rDiv = (a: Rat, b: Rat) => rat(a.num * b.den, a.den * b.num);
const rCmp = (a: Rat, b: Rat) => { const l = a.num * b.den, r = b.num * a.den; return l < r ? -1 : l > r ? 1 : 0; };
const rIs0 = (a: Rat) => a.num === 0n;
const rFloor = (a: Rat): bigint => a.num >= 0n ? a.num / a.den : -((-a.num + a.den - 1n) / a.den);
const rFromBig = (n: bigint) => rat(n, 1n);
export type Sort = 'int' | 'real';
export type Term = { kind: 'const'; value: Rat } | { kind: 'var'; name: string; sort: Sort } | { kind: 'add'; args: Term[] } | { kind: 'sub'; left: Term; right: Term } | { kind: 'neg'; arg: Term } | { kind: 'scale'; k: Rat; arg: Term } | { kind: 'div_k'; arg: Term; d: bigint } | { kind: 'mod_k'; arg: Term; d: bigint } | { kind: 'to_int'; arg: Term } | { kind: 'app'; fn: string; args: Term[] } | { kind: 'ite'; cond: Formula; then: Term; else: Term };
export type Formula = { kind: 'bool'; value: boolean } | { kind: 'bvar'; name: string } | { kind: 'not'; arg: Formula } | { kind: 'and'; args: Formula[] } | { kind: 'or'; args: Formula[] } | { kind: 'implies'; left: Formula; right: Formula } | { kind: 'iff'; left: Formula; right: Formula } | { kind: 'is_int'; arg: Term } | { kind: 'cmp'; op: '=' | '!=' | '<' | '<=' | '>' | '>='; left: Term; right: Term } | { kind: 'b_ite'; cond: Formula; then: Formula; else: Formula };
export interface Model { bools: Record<string, boolean>; nums: Record<string, Rat>; fns: Record<string, Rat> }
export interface FarkasCert { multipliers: Record<string, Rat> }
export type CheckResult = { status: 'sat'; model: Model } | { status: 'unsat'; core: string[]; farkas?: FarkasCert };
// ---------- linear expressions ----------
type LinExpr = { coeffs: Map<string, Rat>; c: Rat };
type Cons = { coeffs: Map<string, Rat>; c: Rat; op: '<=' | '<' | '>=' | '>' | '=' };
const eZero = (): LinExpr => ({ coeffs: new Map(), c: R0 });
const eConst = (v: Rat): LinExpr => ({ coeffs: new Map(), c: v });
const eVar = (n: string): LinExpr => ({ coeffs: new Map([[n, R1]]), c: R0 });
function eAdd(a: LinExpr, b: LinExpr): LinExpr { const m = new Map(a.coeffs); for (const [k, v] of b.coeffs) { const nv = rAdd(m.get(k) ?? R0, v); if (rIs0(nv)) m.delete(k); else m.set(k, nv); } return { coeffs: m, c: rAdd(a.c, b.c) }; }
function eSub(a: LinExpr, b: LinExpr): LinExpr { const m = new Map(a.coeffs); for (const [k, v] of b.coeffs) { const nv = rSub(m.get(k) ?? R0, v); if (rIs0(nv)) m.delete(k); else m.set(k, nv); } return { coeffs: m, c: rSub(a.c, b.c) }; }
function eScale(a: LinExpr, k: Rat): LinExpr { if (rIs0(k)) return eZero(); const m = new Map<string, Rat>(); for (const [kk, v] of a.coeffs) m.set(kk, rMul(v, k)); return { coeffs: m, c: rMul(a.c, k) }; }
function eNeg(a: LinExpr): LinExpr { return eScale(a, rat(-1n)); }
function eKey(e: LinExpr): string { const ks = [...e.coeffs.keys()].sort(); return ks.map(k => `${k}:${e.coeffs.get(k)!.num}/${e.coeffs.get(k)!.den}`).join(',') + `|${e.c.num}/${e.c.den}`; }
function eVal(e: LinExpr, m: Map<string, Rat>): Rat { let s = e.c; for (const [k, v] of e.coeffs) s = rAdd(s, rMul(v, m.get(k) ?? R0)); return s; }
// ---------- LP solver (KACTL simplex, exact) ----------
class LPS {
 n: number; m: number; D: Rat[][]; B: number[]; N: number[];
 constructor(A: Rat[][], b: Rat[], c: Rat[]) { this.n = c.length; this.m = b.length; const n = this.n, m = this.m; this.D = Array.from({ length: m + 2 }, () => Array.from({ length: n + 2 }, () => R0)); this.B = Array(m).fill(0); this.N = Array(n + m + 1).fill(0);
  for (let i = 0; i < m; i++) for (let j = 0; j < n; j++) this.D[i][j] = A[i][j];
  for (let i = 0; i < m; i++) { this.B[i] = n + i; this.D[i][n] = rat(-1n); this.D[i][n + 1] = b[i]; }
  for (let j = 0; j < n; j++) { this.N[j] = j; this.D[m][j] = rNeg(c[j]); }
  this.N[n] = -1; this.D[m + 1][n] = R1; }
 pivot(r: number, s: number) { const D = this.D, m = this.m, n = this.n; const inv = rDiv(R1, D[r][s]);
  for (let i = 0; i < m + 2; i++) if (i !== r) for (let j = 0; j < n + 2; j++) if (j !== s) D[i][j] = rSub(D[i][j], rMul(rMul(D[r][j], D[i][s]), inv));
  for (let j = 0; j < n + 2; j++) if (j !== s) D[r][j] = rMul(D[r][j], inv);
  for (let i = 0; i < m + 2; i++) if (i !== r) D[i][s] = rNeg(rMul(D[i][s], inv));
  D[r][s] = inv; const tb = this.B[r]; this.B[r] = this.N[s]; this.N[s] = tb; }
 simplex1(phase: number): boolean { const D = this.D, m = this.m, n = this.n; const x = phase === 1 ? m + 1 : m;
  while (true) { let s = -1; for (let j = 0; j <= n; j++) { if (phase === 2 && this.N[j] === -1) continue; if (s === -1 || rCmp(D[x][j], D[x][s]) < 0 || (rCmp(D[x][j], D[x][s]) === 0 && this.N[j] < this.N[s])) s = j; }
   if (rCmp(D[x][s], R0) >= 0) return true; let r = -1; for (let i = 0; i < m; i++) if (rCmp(D[i][s], R0) > 0) { if (r === -1 || rCmp(rDiv(D[i][n + 1], D[i][s]), rDiv(D[r][n + 1], D[r][s])) < 0 || (rCmp(rDiv(D[i][n + 1], D[i][s]), rDiv(D[r][n + 1], D[r][s])) === 0 && this.B[i] < this.B[r])) r = i; }
   if (r === -1) return false; this.pivot(r, s); } }
 solve(): { st: 'opt' | 'unb' | 'inf'; val: Rat; x: Rat[] } { const D = this.D, m = this.m, n = this.n; let r = 0; for (let i = 1; i < m; i++) if (rCmp(D[i][n + 1], D[r][n + 1]) < 0) r = i;
  if (m > 0 && rCmp(D[r][n + 1], R0) < 0) { this.pivot(r, n); if (!this.simplex1(1) || rCmp(D[m + 1][n + 1], R0) < 0) return { st: 'inf', val: R0, x: [] };
   if (this.B[r] === -1) { let s = -1; for (let j = 0; j <= n; j++) if (s === -1 || rCmp(D[r][j], D[r][s]) < 0 || (rCmp(D[r][j], D[r][s]) === 0 && this.N[j] < this.N[s])) s = j; this.pivot(r, s); } }
  if (!this.simplex1(2)) return { st: 'unb', val: R0, x: [] }; const x = Array.from({ length: n }, () => R0); for (let i = 0; i < m; i++) if (this.B[i] < n) x[this.B[i]] = D[i][n + 1]; return { st: 'opt', val: D[m][n + 1], x }; }
}
function lpMax(cons: Cons[], obj: LinExpr, vars: string[]): { st: 'opt' | 'unb' | 'inf'; val: Rat; model: Map<string, Rat> } {
 const nv = vars.length * 2; const A: Rat[][] = []; const b: Rat[] = [];
 const row = (coeffs: Map<string, Rat>, rhs: Rat) => { const r = Array.from({ length: nv }, () => R0); vars.forEach((v, i) => { const co = coeffs.get(v) ?? R0; r[2 * i] = co; r[2 * i + 1] = rNeg(co); }); A.push(r); b.push(rhs); };
 for (const cn of cons) { if (cn.op === '<=') row(cn.coeffs, rNeg(cn.c)); else if (cn.op === '>=') { const m = new Map<string, Rat>(); for (const [k, v] of cn.coeffs) m.set(k, rNeg(v)); row(m, cn.c); } else if (cn.op === '=') { row(cn.coeffs, rNeg(cn.c)); const m = new Map<string, Rat>(); for (const [k, v] of cn.coeffs) m.set(k, rNeg(v)); row(m, cn.c); } else if (cn.op === '<') row(cn.coeffs, rNeg(cn.c)); else if (cn.op === '>') { const m = new Map<string, Rat>(); for (const [k, v] of cn.coeffs) m.set(k, rNeg(v)); row(m, cn.c); } }
 const c: Rat[] = []; vars.forEach(v => { const co = obj.coeffs.get(v) ?? R0; c.push(co, rNeg(co)); });
 if (nv === 0) { for (const bb of b) if (rCmp(bb, R0) < 0) return { st: 'inf', val: R0, model: new Map() }; return { st: 'opt', val: obj.c, model: new Map() }; }
 const sol = new LPS(A, b, c).solve(); if (sol.st !== 'opt') return { st: sol.st, val: R0, model: new Map() };
 const model = new Map<string, Rat>(); vars.forEach((v, i) => model.set(v, rSub(sol.x[2 * i], sol.x[2 * i + 1]))); return { st: 'opt', val: rAdd(sol.val, obj.c), model };
}
function solveStrictLP(cons: Cons[], vars: string[]): Map<string, Rat> | null {
 const strict = cons.filter(c => c.op === '<' || c.op === '>');
 if (!strict.length) { const r = lpMax(cons, eZero(), vars); return r.st === 'opt' ? r.model : r.st === 'unb' ? r.model : null; }
 const t = '__tlp'; const vars2 = [...vars, t]; const cons2: Cons[] = [];
 for (const cn of cons) { if (cn.op === '<') { const m = new Map(cn.coeffs); m.set(t, rAdd(m.get(t) ?? R0, R1)); cons2.push({ coeffs: m, c: cn.c, op: '<=' }); } else if (cn.op === '>') { const m = new Map<string, Rat>(); for (const [k, v] of cn.coeffs) m.set(k, rNeg(v)); m.set(t, rAdd(m.get(t) ?? R0, R1)); cons2.push({ coeffs: m, c: rNeg(cn.c), op: '<=' }); } else cons2.push(cn); }
 cons2.push({ coeffs: new Map([[t, R1]]), c: R0, op: '>=' }); cons2.push({ coeffs: new Map([[t, R1]]), c: rat(-1n), op: '<=' });
 const r = lpMax(cons2, eVar(t), vars2); if (r.st !== 'opt' || rCmp(r.val, R0) <= 0) return null; const m = new Map<string, Rat>(); for (const v of vars) m.set(v, r.model.get(v) ?? R0); return m;
}
// ---------- Diophantine ----------
function egcd(a: bigint, b: bigint): [bigint, bigint, bigint] { let [oldR, r] = [a, b]; let [oldS, s] = [1n, 0n]; let [oldT, t] = [0n, 1n]; while (r !== 0n) { const q = oldR / r; [oldR, r] = [r, oldR - q * r]; [oldS, s] = [s, oldS - q * s]; [oldT, t] = [t, oldT - q * t]; } if (oldR < 0n) { oldR = -oldR; oldS = -oldS; oldT = -oldT; } return [oldR, oldS, oldT]; }
function diophantine(eqs: { coeffs: bigint[]; rhs: bigint }[], n: number): { x0: bigint[]; N: bigint[][] } | null {
 let x0 = Array(n).fill(0n); let N: bigint[][] = Array.from({ length: n }, (_, i) => Array.from({ length: n }, (_, j) => i === j ? 1n : 0n)); let d = n;
 for (const eq of eqs) { const c = Array(d).fill(0n); for (let j = 0; j < d; j++) { let s = 0n; for (let i = 0; i < n; i++) s += eq.coeffs[i] * N[i][j]; c[j] = s; } let B = eq.rhs; for (let i = 0; i < n; i++) B -= eq.coeffs[i] * x0[i];
  if (c.every(v => v === 0n)) { if (B !== 0n) return null; continue; }
  let U: bigint[][] = Array.from({ length: d }, (_, i) => Array.from({ length: d }, (_, j) => i === j ? 1n : 0n)); const cur = c.slice();
  for (let i = 1; i < d; i++) { const a = cur[0], bb = cur[i]; if (bb === 0n) continue; const [g, u, v] = egcd(a, bb); for (let r = 0; r < d; r++) { const c0 = U[r][0], ci = U[r][i]; U[r][0] = u * c0 + v * ci; U[r][i] = -(bb / g) * c0 + (a / g) * ci; } cur[0] = g; cur[i] = 0n; }
  const g = cur[0]; if (B % g !== 0n) return null; const t0 = Array.from({ length: d }, (_, r) => U[r][0] * (B / g));
  const nx0 = Array(n).fill(0n); for (let i = 0; i < n; i++) { let s = x0[i]; for (let j = 0; j < d; j++) s += N[i][j] * t0[j]; nx0[i] = s; }
  const nN: bigint[][] = Array.from({ length: n }, () => Array(Math.max(0, d - 1)).fill(0n)); for (let i = 0; i < n; i++) for (let k = 0; k < d - 1; k++) { let s = 0n; for (let j = 0; j < d; j++) s += N[i][j] * U[j][k + 1]; nN[i][k] = s; }
  x0 = nx0; N = nN; d = d - 1; }
 return { x0, N };
}
// ---------- integer LP via stages ----------
const floorDivB = (a: bigint, b: bigint): bigint => a >= 0n ? a / b : -((-a + b - 1n) / b);
const ceilDivB = (a: bigint, b: bigint): bigint => a >= 0n ? (a + b - 1n) / b : -((-a) / b);
function isPropPos(p: Cons, q: Cons): boolean {
 let refP: Rat | null = null, refQ: Rat | null = null;
 for (const [k, v] of p.coeffs) if (!rIs0(v)) { refP = v; refQ = q.coeffs.get(k) ?? R0; break; }
 if (!refP) { if (!rIs0(p.c)) { refP = p.c; refQ = q.c; } else return false; }
 if (!refQ || rIs0(refQ)) return false;
 const k = rDiv(refQ, refP); if (rCmp(k, R0) <= 0) return false;
 const keys = new Set([...p.coeffs.keys(), ...q.coeffs.keys()]);
 for (const key of keys) { const pv = p.coeffs.get(key) ?? R0, qv = q.coeffs.get(key) ?? R0; if (rCmp(qv, rMul(k, pv)) !== 0) return false; }
 return rCmp(q.c, rMul(k, p.c)) === 0;
}
function tightenCons(cons: Cons[], intSet: Set<string>): { changed: boolean; infeasible: boolean } {
 let changed = false;
 for (const cn of cons) {
  let allInt = true; for (const k of cn.coeffs.keys()) if (!intSet.has(k)) { allInt = false; break; }
  if (!allInt) continue;
  if (cn.coeffs.size === 0) {
   const c = rCmp(cn.c, R0);
   const ok = cn.op === '<=' ? c <= 0 : cn.op === '<' ? c < 0 : cn.op === '>=' ? c >= 0 : cn.op === '>' ? c > 0 : c === 0;
   if (!ok) return { changed, infeasible: true };
   continue;
  }
  let L = 1n; const dens: bigint[] = [cn.c.den]; for (const v of cn.coeffs.values()) dens.push(v.den);
  for (const dn of dens) L = L / bgcd(L, dn) * dn;
  const A: bigint[] = []; for (const v of cn.coeffs.values()) A.push(v.num * (L / v.den));
  const C = cn.c.num * (L / cn.c.den);
  let g = 0n; for (const a of A) g = bgcd(g, a);
  if (g === 0n) continue;
  let RHS: bigint, RHS_t: bigint, newOp: Cons['op'] = cn.op;
  if (cn.op === '<=') { RHS = -C; RHS_t = floorDivB(RHS, g) * g; }
  else if (cn.op === '<') { RHS = -C - 1n; RHS_t = floorDivB(RHS, g) * g; newOp = '<='; }
  else if (cn.op === '>=') { RHS = -C; RHS_t = ceilDivB(RHS, g) * g; }
  else if (cn.op === '>') { RHS = -C + 1n; RHS_t = ceilDivB(RHS, g) * g; newOp = '>='; }
  else { RHS = -C; if (RHS % g !== 0n) return { changed, infeasible: true }; continue; }
  if (RHS_t !== RHS || newOp !== cn.op) {
   cn.op = newOp; cn.c = rat(-RHS_t, L); changed = true;
  }
 }
 return { changed, infeasible: false };
}
function solveIntLP(allCons: Cons[], allVars: string[], intSet: Set<string>): Map<string, Rat> | null {
 let cons: Cons[] = allCons.map(c => ({ coeffs: new Map(c.coeffs), c: c.c, op: c.op }));
 const defs = new Map<string, LinExpr>(); let remaining = new Set(allVars);
 while (true) { let idx = -1, rv = ''; for (let i = 0; i < cons.length; i++) { if (cons[i].op !== '=') continue; for (const k of cons[i].coeffs.keys()) if (remaining.has(k) && !intSet.has(k)) { idx = i; rv = k; break; } if (idx >= 0) break; }
  if (idx < 0) break; const eq = cons[idx]; const cr = eq.coeffs.get(rv)!; const def: LinExpr = { coeffs: new Map(), c: rNeg(rDiv(eq.c, cr)) }; for (const [k, v] of eq.coeffs) if (k !== rv) def.coeffs.set(k, rNeg(rDiv(v, cr)));
  cons.splice(idx, 1); remaining.delete(rv);
  for (const cn of cons) { const co = cn.coeffs.get(rv); if (co) { cn.coeffs.delete(rv); for (const [k, v] of def.coeffs) { const nv = rAdd(cn.coeffs.get(k) ?? R0, rMul(co, v)); if (rIs0(nv)) cn.coeffs.delete(k); else cn.coeffs.set(k, nv); } cn.c = rAdd(cn.c, rMul(co, def.c)); } }
  for (const [dk, dv] of defs) { const co = dv.coeffs.get(rv); if (co) { dv.coeffs.delete(rv); for (const [k, v] of def.coeffs) { const nv = rAdd(dv.coeffs.get(k) ?? R0, rMul(co, v)); if (rIs0(nv)) dv.coeffs.delete(k); else dv.coeffs.set(k, nv); } dv.c = rAdd(dv.c, rMul(co, def.c)); } }
  defs.set(rv, def); }
 let curCons = cons; let curRemaining = remaining;
 let curIntSet = new Set([...curRemaining].filter(v => intSet.has(v)));
 let freshCnt = 0;
 const freshName = () => { let n = ''; do { n = `__p${freshCnt++}`; } while (curRemaining.has(n) || defs.has(n)); return n; };
 for (let round = 0; round < 20; round++) {
  let changed = true, iter = 0;
  while (changed && iter++ < 100) {
   changed = false;
   const t = tightenCons(curCons, curIntSet); if (t.infeasible) return null; if (t.changed) changed = true;
   let found = false;
   outer: for (let i = 0; i < curCons.length; i++) for (let j = i + 1; j < curCons.length; j++) {
    const a = curCons[i], b = curCons[j];
    if ((a.op === '<=' && b.op === '>=') || (a.op === '>=' && b.op === '<=')) {
     if (isPropPos(a, b)) { curCons.splice(j, 1); curCons.splice(i, 1); curCons.push({ coeffs: new Map(a.coeffs), c: a.c, op: '=' }); changed = true; found = true; break outer; }
    }
   }
   if (found) continue;
  }
  const eqs = curCons.filter(c => c.op === '=');
  const nonTrivial = eqs.filter(e => e.coeffs.size > 0);
  if (!nonTrivial.length) { curCons = curCons.filter(c => c.op !== '=' || c.coeffs.size === 0); break; }
  if (nonTrivial.some(e => [...e.coeffs.keys()].some(k => !curIntSet.has(k)))) break;
  const curIntVars = [...curRemaining].filter(v => curIntSet.has(v));
  const curRealVars = [...curRemaining].filter(v => !curIntSet.has(v));
  const eqBig: { coeffs: bigint[]; rhs: bigint }[] = [];
  for (const e of nonTrivial) { let L = 1n; const dens: bigint[] = [e.c.den]; for (const v of e.coeffs.values()) dens.push(v.den); for (const dn of dens) L = L / bgcd(L, dn) * dn; const coeffs = curIntVars.map(v => { const co = e.coeffs.get(v) ?? R0; return co.num * (L / co.den); }); const rhs = -e.c.num * (L / e.c.den); eqBig.push({ coeffs, rhs }); }
  const param = diophantine(eqBig, curIntVars.length); if (!param) return null;
  const d = param.N.length ? param.N[0].length : 0;
  const tVars: string[] = []; for (let i = 0; i < d; i++) tVars.push(freshName());
  const subst = (expr: LinExpr): LinExpr => { const nd: LinExpr = { coeffs: new Map(), c: expr.c }; for (const [k, v] of expr.coeffs) { if (curIntSet.has(k)) { const ii = curIntVars.indexOf(k); nd.c = rAdd(nd.c, rMul(v, rFromBig(param.x0[ii]))); for (let kk = 0; kk < d; kk++) { const nv = rAdd(nd.coeffs.get(tVars[kk]) ?? R0, rMul(v, rFromBig(param.N[ii][kk]))); if (rIs0(nv)) nd.coeffs.delete(tVars[kk]); else nd.coeffs.set(tVars[kk], nv); } } else nd.coeffs.set(k, v); } return nd; };
  const newCons: Cons[] = []; for (const cn of curCons) { if (cn.op === '=') continue; const s = subst({ coeffs: cn.coeffs, c: cn.c }); newCons.push({ coeffs: s.coeffs, c: s.c, op: cn.op }); }
  curCons = newCons;
  for (const [dk, dv] of [...defs]) defs.set(dk, subst(dv));
  curIntVars.forEach((v, i) => { const nd: LinExpr = { coeffs: new Map(), c: rFromBig(param.x0[i]) }; for (let kk = 0; kk < d; kk++) { const co = param.N[i][kk]; if (co !== 0n) nd.coeffs.set(tVars[kk], rFromBig(co)); } defs.set(v, nd); });
  curRemaining = new Set([...tVars, ...curRealVars]); curIntSet = new Set(tVars);
 }
 const remVars = [...curRemaining]; const remInt = curIntSet;
 let bbNodes = 0;
 const bb = (cs: Cons[]): Map<string, Rat> | null => {
  if (++bbNodes > 20000) return null;
  const cs2 = cs.map(c => ({ coeffs: new Map(c.coeffs), c: c.c, op: c.op }));
  let ch = true, it = 0; while (ch && it++ < 50) { const t = tightenCons(cs2, remInt); if (t.infeasible) return null; ch = t.changed; }
  const m = solveStrictLP(cs2, remVars); if (!m) return null;
  for (const v of remInt) { const val = m.get(v) ?? R0; if (val.den !== 1n) { const fl = rFloor(val); const c1: Cons = { coeffs: new Map([[v, R1]]), c: rFromBig(-fl), op: '<=' }; const r1 = bb([...cs2, c1]); if (r1) return r1; const c2: Cons = { coeffs: new Map([[v, R1]]), c: rFromBig(-fl - 1n), op: '>=' }; return bb([...cs2, c2]); } }
  return m; };
 const sol = bb(curCons); if (!sol) return null;
 const full = new Map<string, Rat>(); for (const v of remVars) full.set(v, sol.get(v) ?? R0);
 for (const [k, dv] of defs) full.set(k, eVal(dv, full));
 for (const v of allVars) if (!full.has(v)) full.set(v, R0);
 return full;
}
// ---------- traversal helpers ----------
function walkTerm(t: Term, fn: (t: Term) => void) { fn(t); if (t.kind === 'add') t.args.forEach(a => walkTerm(a, fn)); else if (t.kind === 'sub') { walkTerm(t.left, fn); walkTerm(t.right, fn); } else if (t.kind === 'neg' || t.kind === 'scale' || t.kind === 'div_k' || t.kind === 'mod_k' || t.kind === 'to_int') walkTerm(t.arg, fn); else if (t.kind === 'app') t.args.forEach(a => walkTerm(a, fn)); else if (t.kind === 'ite') { walkFormula(t.cond, fn); walkTerm(t.then, fn); walkTerm(t.else, fn); } }
function walkFormula(f: Formula, fn: (t: Term) => void) { if (f.kind === 'not') walkFormula(f.arg, fn); else if (f.kind === 'and' || f.kind === 'or') f.args.forEach(a => walkFormula(a, fn)); else if (f.kind === 'implies' || f.kind === 'iff') { walkFormula(f.left, fn); walkFormula(f.right, fn); } else if (f.kind === 'is_int') walkTerm(f.arg, fn); else if (f.kind === 'cmp') { walkTerm(f.left, fn); walkTerm(f.right, fn); } else if (f.kind === 'b_ite') { walkFormula(f.cond, fn); walkFormula(f.then, fn); walkFormula(f.else, fn); } }
function validateFormula(f: Formula) { walkFormula(f, t => { if ((t.kind === 'div_k' || t.kind === 'mod_k') && t.d === 0n) throw new Error('div0'); }); }
function collectSorts(f: Formula, m: Map<string, Sort>) { walkFormula(f, t => { if (t.kind === 'var') { const ex = m.get(t.name); if (ex && ex !== t.sort) throw new Error('sort conflict'); m.set(t.name, t.sort); } }); }
function negateFormula(f: Formula): Formula { switch (f.kind) { case 'bool': return { kind: 'bool', value: !f.value }; case 'bvar': return { kind: 'not', arg: f }; case 'not': return f.arg; case 'and': return { kind: 'or', args: f.args.map(negateFormula) }; case 'or': return { kind: 'and', args: f.args.map(negateFormula) }; case 'implies': return { kind: 'and', args: [f.left, negateFormula(f.right)] }; case 'iff': return { kind: 'or', args: [{ kind: 'and', args: [f.left, negateFormula(f.right)] }, { kind: 'and', args: [negateFormula(f.left), f.right] }] }; case 'is_int': return { kind: 'not', arg: f }; case 'cmp': { const flip: any = { '=': '!=', '!=': '=', '<': '>=', '<=': '>', '>': '<=', '>=': '<' }; return { kind: 'cmp', op: flip[f.op], left: f.left, right: f.right }; } case 'b_ite': return { kind: 'b_ite', cond: f.cond, then: negateFormula(f.then), else: negateFormula(f.else) }; } }
// ---------- solver state ----------
type Atom = { fn: string; args: LinExpr[]; v: string; key: string };
type State = { vars: Map<string, Sort>; intVars: Set<string>; cons: Cons[]; atoms: Atom[]; bools: Map<string, boolean>; fresh: number };
const copyState = (s: State): State => ({ vars: new Map(s.vars), intVars: new Set(s.intVars), cons: s.cons.slice(), atoms: s.atoms.slice(), bools: new Map(s.bools), fresh: s.fresh });
function freshVar(s: State, sort: Sort): string { let n = ''; do { n = `__f${s.fresh++}`; } while (s.vars.has(n)); s.vars.set(n, sort); if (sort === 'int') s.intVars.add(n); return n; }
type Outcome = { e: LinExpr; s: State; pend: Formula[] };
function linTerm(t: Term, st: State): Outcome[] {
 switch (t.kind) {
  case 'const': return [{ e: eConst(t.value), s: st, pend: [] }];
  case 'var': { const s2 = copyState(st); if (!s2.vars.has(t.name)) { s2.vars.set(t.name, t.sort); if (t.sort === 'int') s2.intVars.add(t.name); } else if (s2.vars.get(t.name) !== t.sort) throw new Error('sort conflict'); return [{ e: eVar(t.name), s: s2, pend: [] }]; }
  case 'add': { let outs: Outcome[] = [{ e: eZero(), s: st, pend: [] }]; for (const a of t.args) { const no: Outcome[] = []; for (const o of outs) for (const o2 of linTerm(a, o.s)) no.push({ e: eAdd(o.e, o2.e), s: o2.s, pend: [...o.pend, ...o2.pend] }); outs = no; } return outs; }
  case 'sub': { const res: Outcome[] = []; for (const o1 of linTerm(t.left, st)) for (const o2 of linTerm(t.right, o1.s)) res.push({ e: eSub(o1.e, o2.e), s: o2.s, pend: [...o1.pend, ...o2.pend] }); return res; }
  case 'neg': return linTerm(t.arg, st).map(o => ({ e: eNeg(o.e), s: o.s, pend: o.pend }));
  case 'scale': return linTerm(t.arg, st).map(o => ({ e: eScale(o.e, t.k), s: o.s, pend: o.pend }));
  case 'div_k': case 'mod_k': { if (t.d === 0n) throw new Error('div0'); const res: Outcome[] = []; for (const o of linTerm(t.arg, st)) { const s2 = o.s; const q = freshVar(s2, 'int'), r = freshVar(s2, 'int'); const ad = t.d < 0n ? -t.d : t.d; const eq: LinExpr = eSub(o.e, eAdd(eScale(eVar(q), rFromBig(t.d)), eVar(r))); s2.cons.push({ coeffs: eq.coeffs, c: eq.c, op: '=' }); s2.cons.push({ coeffs: new Map([[r, R1]]), c: R0, op: '>=' }); s2.cons.push({ coeffs: new Map([[r, R1]]), c: rFromBig(-ad), op: '<' }); res.push({ e: eVar(t.kind === 'div_k' ? q : r), s: s2, pend: o.pend }); } return res; }
  case 'to_int': { const res: Outcome[] = []; for (const o of linTerm(t.arg, st)) { const s2 = o.s; const tv = freshVar(s2, 'int'); const d1 = eSub(o.e, eVar(tv)); s2.cons.push({ coeffs: d1.coeffs, c: d1.c, op: '>=' }); const d2 = eSub(o.e, eVar(tv)); s2.cons.push({ coeffs: d2.coeffs, c: rSub(d2.c, R1), op: '<' }); res.push({ e: eVar(tv), s: s2, pend: o.pend }); } return res; }
  case 'app': { let combos: { args: LinExpr[]; s: State; pend: Formula[] }[] = [{ args: [], s: st, pend: [] }]; for (const a of t.args) { const nc: typeof combos = []; for (const cb of combos) for (const o of linTerm(a, cb.s)) nc.push({ args: [...cb.args, o.e], s: o.s, pend: [...cb.pend, ...o.pend] }); combos = nc; }
   return combos.map(cb => { const key = t.fn + '(' + cb.args.map(eKey).join(',') + ')'; let atom = cb.s.atoms.find(x => x.key === key); if (!atom) { const v = freshVar(cb.s, 'real'); atom = { fn: t.fn, args: cb.args, v, key }; cb.s.atoms.push(atom); } return { e: eVar(atom.v), s: cb.s, pend: cb.pend }; }); }
  case 'ite': { const res: Outcome[] = []; for (const o of linTerm(t.then, st)) res.push({ e: o.e, s: o.s, pend: [t.cond, ...o.pend] }); for (const o of linTerm(t.else, copyState(st))) res.push({ e: o.e, s: o.s, pend: [{ kind: 'not', arg: t.cond }, ...o.pend] }); return res; }
 }
}
type SatRes = { bools: Map<string, boolean>; nums: Map<string, Rat>; atoms: Atom[]; vars: Map<string, Sort> };
function entailedEqual(diff: LinExpr, cons: Cons[], vars: string[]): boolean { const closure = cons.map(c => c.op === '<' ? { ...c, op: '<=' as const } : c.op === '>' ? { ...c, op: '>=' as const } : c); const mx = lpMax(closure, diff, vars); if (mx.st === 'unb') return false; if (mx.st === 'inf') return true; if (rCmp(mx.val, R0) > 0) return false; const mn = lpMax(closure, eNeg(diff), vars); if (mn.st === 'unb') return false; if (mn.st === 'inf') return true; return rCmp(mn.val, R0) <= 0; }
function solveLinearEUF(st: State): SatRes | null {
 const varsList = [...st.vars.keys()];
 const rec = (extra: Cons[]): SatRes | null => { const all = [...st.cons, ...extra]; const model = solveIntLP(all, varsList, st.intVars); if (!model) return null;
  for (let i = 0; i < st.atoms.length; i++) for (let j = i + 1; j < st.atoms.length; j++) { const A = st.atoms[i], B = st.atoms[j]; if (A.fn !== B.fn || A.args.length !== B.args.length) continue; let allEq = true; for (let k = 0; k < A.args.length; k++) if (!entailedEqual(eSub(A.args[k], B.args[k]), all, varsList)) { allEq = false; break; } if (allEq) { const ad = eSub(eVar(A.v), eVar(B.v)); if (!entailedEqual(ad, all, varsList)) return rec([...extra, { coeffs: ad.coeffs, c: ad.c, op: '=' }]); } }
  for (let i = 0; i < st.atoms.length; i++) for (let j = i + 1; j < st.atoms.length; j++) { const A = st.atoms[i], B = st.atoms[j]; if (A.fn !== B.fn || A.args.length !== B.args.length) continue; let eq = true; for (let k = 0; k < A.args.length; k++) if (rCmp(eVal(A.args[k], model), eVal(B.args[k], model)) !== 0) { eq = false; break; } if (eq && rCmp(model.get(A.v) ?? R0, model.get(B.v) ?? R0) !== 0) {
   for (let k = 0; k < A.args.length; k++) for (const dir of ['<', '>'] as const) { const d = eSub(A.args[k], B.args[k]); const r = rec([...extra, { coeffs: d.coeffs, c: d.c, op: dir }]); if (r) return r; }
   const eqs: Cons[] = []; for (let k = 0; k < A.args.length; k++) { const d = eSub(A.args[k], B.args[k]); eqs.push({ coeffs: d.coeffs, c: d.c, op: '=' }); } const ad = eSub(eVar(A.v), eVar(B.v)); eqs.push({ coeffs: ad.coeffs, c: ad.c, op: '=' }); return rec([...extra, ...eqs]); } }
  return { bools: st.bools, nums: model, atoms: st.atoms, vars: st.vars }; };
 return rec([]);
}
function solveList(fs: Formula[], st: State): SatRes | null {
 if (!fs.length) return solveLinearEUF(st); const f = fs[0], rest = fs.slice(1);
 switch (f.kind) {
  case 'bool': return f.value ? solveList(rest, st) : null;
  case 'bvar': { const ex = st.bools.get(f.name); if (ex === true) return solveList(rest, st); if (ex === false) return null; const s2 = copyState(st); s2.bools.set(f.name, true); return solveList(rest, s2); }
  case 'not': { const a = f.arg; if (a.kind === 'bool') return solveList([{ kind: 'bool', value: !a.value }, ...rest], st); if (a.kind === 'bvar') { const ex = st.bools.get(a.name); if (ex === false) return solveList(rest, st); if (ex === true) return null; const s2 = copyState(st); s2.bools.set(a.name, false); return solveList(rest, s2); } if (a.kind === 'not') return solveList([a.arg, ...rest], st); if (a.kind === 'is_int') { for (const o of linTerm(a.arg, st)) { const s2 = o.s; const tv = freshVar(s2, 'int'); const d1 = eSub(o.e, eVar(tv)); s2.cons.push({ coeffs: d1.coeffs, c: d1.c, op: '>' }); const d2 = eSub(o.e, eVar(tv)); s2.cons.push({ coeffs: d2.coeffs, c: rSub(d2.c, R1), op: '<' }); const r = solveList([...o.pend, ...rest], s2); if (r) return r; } return null; } return solveList([negateFormula(a), ...rest], st); }
  case 'and': return solveList([...f.args, ...rest], st);
  case 'or': { for (const a of f.args) { const r = solveList([a, ...rest], copyState(st)); if (r) return r; } return null; }
  case 'implies': return solveList([{ kind: 'or', args: [negateFormula(f.left), f.right] }, ...rest], st);
  case 'iff': return solveList([{ kind: 'or', args: [{ kind: 'and', args: [f.left, f.right] }, { kind: 'and', args: [negateFormula(f.left), negateFormula(f.right)] }] }, ...rest], st);
  case 'b_ite': { const r1 = solveList([f.cond, f.then, ...rest], copyState(st)); if (r1) return r1; return solveList([{ kind: 'not', arg: f.cond }, f.else, ...rest], copyState(st)); }
  case 'is_int': { for (const o of linTerm(f.arg, st)) { const s2 = o.s; const tv = freshVar(s2, 'int'); const d = eSub(o.e, eVar(tv)); s2.cons.push({ coeffs: d.coeffs, c: d.c, op: '=' }); const r = solveList([...o.pend, ...rest], s2); if (r) return r; } return null; }
  case 'cmp': { for (const oL of linTerm(f.left, st)) for (const oR of linTerm(f.right, oL.s)) { const e = eSub(oL.e, oR.e); const pend = [...oL.pend, ...oR.pend]; if (f.op === '!=') { for (const dir of ['<', '>'] as const) { const s2 = copyState(oR.s); s2.cons.push({ coeffs: e.coeffs, c: e.c, op: dir }); const r = solveList([...pend, ...rest], s2); if (r) return r; } } else { const s2 = oR.s; s2.cons.push({ coeffs: e.coeffs, c: e.c, op: f.op }); const r = solveList([...pend, ...rest], s2); if (r) return r; } } return null; }
 }
}
// ---------- model building ----------
function evalTerm(t: Term, nums: Map<string, Rat>, bools: Map<string, boolean>, fns: Map<string, Rat>): Rat {
 switch (t.kind) { case 'const': return t.value; case 'var': return nums.get(t.name) ?? R0; case 'add': { let s = R0; for (const a of t.args) s = rAdd(s, evalTerm(a, nums, bools, fns)); return s; } case 'sub': return rSub(evalTerm(t.left, nums, bools, fns), evalTerm(t.right, nums, bools, fns)); case 'neg': return rNeg(evalTerm(t.arg, nums, bools, fns)); case 'scale': return rMul(t.k, evalTerm(t.arg, nums, bools, fns));
  case 'div_k': case 'mod_k': { const a = evalTerm(t.arg, nums, bools, fns); const ai = a.num; const ad = t.d < 0n ? -t.d : t.d; const r = ((ai % ad) + ad) % ad; const q = (ai - r) / t.d; return rFromBig(t.kind === 'div_k' ? q : r); }
  case 'to_int': return rFromBig(rFloor(evalTerm(t.arg, nums, bools, fns)));
  case 'app': { const av = t.args.map(a => evalTerm(a, nums, bools, fns)); const key = `${t.fn}(${av.map(r => r.den === 1n ? `${r.num}` : `${r.num}/${r.den}`).join(',')})`; return fns.get(key) ?? R0; }
  case 'ite': return evalFormula(t.cond, nums, bools, fns) ? evalTerm(t.then, nums, bools, fns) : evalTerm(t.else, nums, bools, fns); } }
function evalFormula(f: Formula, nums: Map<string, Rat>, bools: Map<string, boolean>, fns: Map<string, Rat>): boolean {
 switch (f.kind) { case 'bool': return f.value; case 'bvar': return bools.get(f.name) ?? false; case 'not': return !evalFormula(f.arg, nums, bools, fns); case 'and': return f.args.every(a => evalFormula(a, nums, bools, fns)); case 'or': return f.args.some(a => evalFormula(a, nums, bools, fns)); case 'implies': return !evalFormula(f.left, nums, bools, fns) || evalFormula(f.right, nums, bools, fns); case 'iff': return evalFormula(f.left, nums, bools, fns) === evalFormula(f.right, nums, bools, fns); case 'is_int': return evalTerm(f.arg, nums, bools, fns).den === 1n; case 'cmp': { const l = evalTerm(f.left, nums, bools, fns), r = evalTerm(f.right, nums, bools, fns); const c = rCmp(l, r); return f.op === '=' ? c === 0 : f.op === '!=' ? c !== 0 : f.op === '<' ? c < 0 : f.op === '<=' ? c <= 0 : f.op === '>' ? c > 0 : c >= 0; } case 'b_ite': return evalFormula(f.cond, nums, bools, fns) ? evalFormula(f.then, nums, bools, fns) : evalFormula(f.else, nums, bools, fns); } }
function termSize(t: Term): number { let s = 1; walkTerm(t, () => s++); return s; }
function buildModel(res: SatRes, formulas: Formula[]): Model {
 const bools = new Map(res.bools); const nums = new Map(res.nums);
 const allBvars = new Set<string>(); const allVars = new Map<string, Sort>(); const apps: Term[] = [];
 const collectF = (f: Formula) => { const rec = (ff: Formula) => { if (ff.kind === 'bvar') allBvars.add(ff.name); walkFormula(ff, t => { if (t.kind === 'var') allVars.set(t.name, t.sort); if (t.kind === 'app') apps.push(t); }); if (ff.kind === 'not') rec(ff.arg); else if (ff.kind === 'and' || ff.kind === 'or') ff.args.forEach(rec); else if (ff.kind === 'implies' || ff.kind === 'iff') { rec(ff.left); rec(ff.right); } else if (ff.kind === 'b_ite') { rec(ff.cond); rec(ff.then); rec(ff.else); } }; rec(f); };
 formulas.forEach(collectF);
 for (const b of allBvars) if (!bools.has(b)) bools.set(b, false);
 for (const [n, s] of allVars) if (!nums.has(n)) nums.set(n, R0);
 const fns = new Map<string, Rat>();
 for (const at of res.atoms) { const av = at.args.map(e => eVal(e, nums)); const key = `${at.fn}(${av.map(r => r.den === 1n ? `${r.num}` : `${r.num}/${r.den}`).join(',')})`; fns.set(key, nums.get(at.v) ?? R0); }
 apps.sort((a, b) => termSize(a) - termSize(b));
 for (const t of apps) { if (t.kind !== 'app') continue; const av = t.args.map(a => evalTerm(a, nums, bools, fns)); const key = `${t.fn}(${av.map(r => r.den === 1n ? `${r.num}` : `${r.num}/${r.den}`).join(',')})`; if (!fns.has(key)) fns.set(key, R0); }
 return { bools: Object.fromEntries(bools), nums: Object.fromEntries(nums), fns: Object.fromEntries(fns) };
}
// ---------- Farkas ----------
function simpleLin(t: Term): LinExpr | null { switch (t.kind) { case 'const': return eConst(t.value); case 'var': return eVar(t.name); case 'add': { let e = eZero(); for (const a of t.args) { const x = simpleLin(a); if (!x) return null; e = eAdd(e, x); } return e; } case 'sub': { const l = simpleLin(t.left), r = simpleLin(t.right); return l && r ? eSub(l, r) : null; } case 'neg': { const x = simpleLin(t.arg); return x ? eNeg(x) : null; } case 'scale': { const x = simpleLin(t.arg); return x ? eScale(x, t.k) : null; } default: return null; } }
function computeFarkas(list: { label: string; formula: Formula }[]): FarkasCert | null {
 type Canon = { e: LinExpr; strict: boolean; eq: boolean; label: string }; const canons: Canon[] = []; const varsSet = new Set<string>();
 for (const it of list) { const f = it.formula; if (f.kind !== 'cmp') return null; const l = simpleLin(f.left), r = simpleLin(f.right); if (!l || !r) return null; let e = eSub(l, r); let strict = false, eq = false; if (f.op === '<=') {} else if (f.op === '<') strict = true; else if (f.op === '>=') e = eNeg(e); else if (f.op === '>') { e = eNeg(e); strict = true; } else if (f.op === '=') eq = true; else return null; canons.push({ e, strict, eq, label: it.label }); for (const k of e.coeffs.keys()) varsSet.add(k); }
 const vars = [...varsSet]; const tryCase = (mode: number): Map<string, Rat> | null => { const cons: Cons[] = []; for (const v of vars) { const m = new Map<string, Rat>(); canons.forEach((cn, i) => { const co = cn.e.coeffs.get(v) ?? R0; if (!rIs0(co)) m.set(cn.label, co); }); cons.push({ coeffs: m, c: R0, op: '=' }); }
  { const m = new Map<string, Rat>(); canons.forEach(cn => { if (!rIs0(cn.e.c)) m.set(cn.label, cn.e.c); }); cons.push({ coeffs: m, c: mode === 1 ? rat(-1n) : R0, op: '=' }); }
  if (mode === 2) { const m = new Map<string, Rat>(); canons.forEach(cn => { if (cn.strict) m.set(cn.label, R1); }); cons.push({ coeffs: m, c: rat(-1n), op: '=' }); }
  canons.forEach(cn => { if (!cn.eq) cons.push({ coeffs: new Map([[cn.label, R1]]), c: R0, op: '>=' }); });
  const labels = canons.map(c => c.label); const r = lpMax(cons, eZero(), labels); if (r.st !== 'opt') return null; return r.model; };
 let y = tryCase(1); if (!y) y = tryCase(2); if (!y) return null; const mult: Record<string, Rat> = {}; for (const cn of canons) { const v = y.get(cn.label) ?? R0; if (!rIs0(v)) mult[cn.label] = v; } return { multipliers: mult };
}
function isPureLRA(list: { label: string; formula: Formula }[]): boolean { for (const it of list) { const f = it.formula; if (f.kind !== 'cmp' || f.op === '!=') return false; let bad = false; walkFormula(f, t => { if (t.kind === 'app' || t.kind === 'ite' || t.kind === 'div_k' || t.kind === 'mod_k' || t.kind === 'to_int') bad = true; if (t.kind === 'var' && t.sort !== 'real') bad = true; }); if (bad) return false; } return true; }
// ---------- solver class ----------
export class UfliraSolver {
 private assertions: { label: string; formula: Formula }[] = []; private stack: { label: string; formula: Formula }[][] = [];
 push(): void { this.stack.push(this.assertions.slice()); }
 pop(): void { const s = this.stack.pop(); if (!s) throw new Error('pop empty'); this.assertions = s; }
 assert(label: string, formula: Formula): void { if (this.assertions.some(a => a.label === label)) throw new Error('duplicate label'); validateFormula(formula); const m = new Map<string, Sort>(); for (const a of this.assertions) collectSorts(a.formula, m); collectSorts(formula, m); this.assertions.push({ label, formula }); }
 private solveProblem(list: { label: string; formula: Formula }[]): CheckResult {
  const formulas = list.map(x => x.formula); const st: State = { vars: new Map(), intVars: new Set(), cons: [], atoms: [], bools: new Map(), fresh: 0 };
  const res = solveList(formulas, st);
  if (res) return { status: 'sat', model: buildModel(res, formulas) };
  if (isPureLRA(list)) { const fk = computeFarkas(list); if (fk) { const core = Object.keys(fk.multipliers); return { status: 'unsat', core, farkas: fk }; } }
  let core = list.map(x => x.label); for (const lab of [...core]) { const trial = list.filter(x => core.includes(x.label) && x.label !== lab); const st2: State = { vars: new Map(), intVars: new Set(), cons: [], atoms: [], bools: new Map(), fresh: 0 }; const r2 = solveList(trial.map(x => x.formula), st2); if (!r2) core = core.filter(x => x !== lab); }
  return { status: 'unsat', core }; }
 check(): CheckResult { return this.solveProblem(this.assertions); }
 checkWithAssumptions(assumptions: Array<{ label: string; formula: Formula }>): CheckResult { const seen = new Set(this.assertions.map(a => a.label)); for (const a of assumptions) { if (seen.has(a.label)) throw new Error('duplicate label'); seen.add(a.label); validateFormula(a.formula); } const m = new Map<string, Sort>(); for (const a of this.assertions) collectSorts(a.formula, m); for (const a of assumptions) collectSorts(a.formula, m); return this.solveProblem([...this.assertions, ...assumptions]); }
}
