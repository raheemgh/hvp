import assert from 'node:assert/strict';
import path from 'node:path';
import { pathToFileURL } from 'node:url';

type Mod = typeof import('./uflira_ref.ts');
type Rat = { readonly num: bigint; readonly den: bigint };
type Sort = 'int' | 'real';
type Term = import('./uflira_ref.ts').Term;
type Formula = import('./uflira_ref.ts').Formula;
type Model = import('./uflira_ref.ts').Model;
type CheckResult = import('./uflira_ref.ts').CheckResult;

const targetArg = process.argv[2] || './uflira_ref.ts';
const targetUrl = pathToFileURL(path.resolve(targetArg)).href;

// Independent Exact Rational Arithmetic & Formula/Model/Farkas Verifiers
function absB(n: bigint): bigint { return n < 0n ? -n : n; }
function gcdB(a: bigint, b: bigint): bigint {
  let x = absB(a), y = absB(b);
  while (y !== 0n) { const t = x % y; x = y; y = t; }
  return x === 0n ? 1n : x;
}
function floorDivB(a: bigint, b: bigint): bigint {
  const q = a / b;
  const r = a % b;
  return r < 0n ? q - 1n : q;
}
function qNorm(n: bigint, d: bigint = 1n): Rat {
  assert.notEqual(d, 0n, 'Zero denominator');
  if (n === 0n) return { num: 0n, den: 1n };
  if (d < 0n) { n = -n; d = -d; }
  const g = gcdB(n, d);
  return { num: n / g, den: d / g };
}
function assertNormalized(r: any, ctx: string): Rat {
  assert.equal(typeof r, 'object', `${ctx}: not an object`);
  assert.ok(r !== null, `${ctx}: null`);
  assert.equal(typeof r.num, 'bigint', `${ctx}: num not bigint`);
  assert.equal(typeof r.den, 'bigint', `${ctx}: den not bigint`);
  assert.ok(r.den > 0n, `${ctx}: den must be > 0n, got ${r.den}`);
  assert.equal(gcdB(r.num, r.den), 1n, `${ctx}: rat not reduced ${r.num}/${r.den}`);
  if (r.num === 0n) assert.equal(r.den, 1n, `${ctx}: zero must be 0n/1n`);
  return r;
}
const qAdd = (a: Rat, b: Rat) => qNorm(a.num * b.den + b.num * a.den, a.den * b.den);
const qSub = (a: Rat, b: Rat) => qNorm(a.num * b.den - b.num * a.den, a.den * b.den);
const qMul = (a: Rat, b: Rat) => qNorm(a.num * b.num, a.den * b.den);
const qNeg = (a: Rat) => qNorm(-a.num, a.den);
const qCmp = (a: Rat, b: Rat) => { const l = a.num * b.den, r = b.num * a.den; return l < r ? -1 : l > r ? 1 : 0; };
const qKey = (r: Rat) => (r.den === 1n ? `${r.num}` : `${r.num}/${r.den}`);

function bouteDivMod(n: bigint, d: bigint): { q: bigint; r: bigint } {
  assert.notEqual(d, 0n, 'd must be non-zero');
  const absD = absB(d);
  let r = n % absD;
  if (r < 0n) r += absD;
  const q = (n - r) / d;
  assert.equal(d * q + r, n, 'Euclidean identity violated');
  assert.ok(r >= 0n && r < absD, 'Euclidean remainder out of range');
  return { q, r };
}

function verifySatModel(formulas: Array<{ label: string; formula: Formula }>, model: Model): void {
  assert.ok(model && typeof model === 'object', 'model missing');
  assert.ok(model.bools && model.nums && model.fns, 'model sections (bools/nums/fns) missing');
  for (const [k, v] of Object.entries(model.nums)) assertNormalized(v, `model.nums.${k}`);
  for (const [k, v] of Object.entries(model.fns)) assertNormalized(v, `model.fns[${k}]`);

  const seenApp = new Map<string, Rat>();
  const evalT = (t: Term): Rat => {
    switch (t.kind) {
      case 'const': return assertNormalized(qNorm(t.value.num, t.value.den), 'const');
      case 'var': {
        assert.ok(Object.prototype.hasOwnProperty.call(model.nums, t.name), `Missing numeric var '${t.name}' in model.nums`);
        const val = assertNormalized(model.nums[t.name], `var ${t.name}`);
        if (t.sort === 'int') assert.equal(val.den, 1n, `Int var '${t.name}' assigned non-integer ${qKey(val)}`);
        return val;
      }
      case 'add': return t.args.reduce((acc, a) => qAdd(acc, evalT(a)), qNorm(0n));
      case 'sub': return qSub(evalT(t.left), evalT(t.right));
      case 'neg': return qNeg(evalT(t.arg));
      case 'scale': return qMul(qNorm(t.k.num, t.k.den), evalT(t.arg));
      case 'div_k': {
        const av = evalT(t.arg);
        assert.equal(av.den, 1n, `div_k arg evaluated to non-integer ${qKey(av)}`);
        return qNorm(bouteDivMod(av.num, t.d).q);
      }
      case 'mod_k': {
        const av = evalT(t.arg);
        assert.equal(av.den, 1n, `mod_k arg evaluated to non-integer ${qKey(av)}`);
        return qNorm(bouteDivMod(av.num, t.d).r);
      }
      case 'to_int': {
        const av = evalT(t.arg);
        return qNorm(floorDivB(av.num, av.den));
      }
      case 'app': {
        const argVals = t.args.map(evalT);
        const key = `${t.fn}(${argVals.map(qKey).join(',')})`;
        assert.ok(Object.prototype.hasOwnProperty.call(model.fns, key), `Missing fn entry '${key}' in model.fns`);
        const val = assertNormalized(model.fns[key], `model.fns[${key}]`);
        if (seenApp.has(key)) {
          const prev = seenApp.get(key)!;
          assert.ok(prev.num === val.num && prev.den === val.den, `Congruence violated on ${key}: ${qKey(prev)} vs ${qKey(val)}`);
        } else seenApp.set(key, val);
        return val;
      }
      case 'ite': return evalF(t.cond) ? evalT(t.then) : evalT(t.else);
    }
  };
  const evalF = (f: Formula): boolean => {
    switch (f.kind) {
      case 'bool': return f.value;
      case 'bvar':
        assert.ok(Object.prototype.hasOwnProperty.call(model.bools, f.name), `Missing bool var '${f.name}' in model.bools`);
        assert.equal(typeof model.bools[f.name], 'boolean');
        return model.bools[f.name];
      case 'not': return !evalF(f.arg);
      case 'and': return f.args.every(evalF);
      case 'or': return f.args.some(evalF);
      case 'implies': return !evalF(f.left) || evalF(f.right);
      case 'iff': return evalF(f.left) === evalF(f.right);
      case 'is_int': return evalT(f.arg).den === 1n;
      case 'b_ite': return evalF(f.cond) ? evalF(f.then) : evalF(f.else);
      case 'cmp': {
        const c = qCmp(evalT(f.left), evalT(f.right));
        if (f.op === '=') return c === 0;
        if (f.op === '!=') return c !== 0;
        if (f.op === '<') return c < 0;
        if (f.op === '<=') return c <= 0;
        if (f.op === '>') return c > 0;
        return c >= 0;
      }
    }
  };

  for (const { label, formula } of formulas) {
    assert.equal(evalF(formula), true, `Model FAILS assertion '${label}'!`);
  }
}

function verifyFarkasCert(
  assertions: Array<{ label: string; formula: Formula }>,
  res: CheckResult
): void {
  assert.equal(res.status, 'unsat', 'Expected unsat');
  assert.ok(res.farkas && res.farkas.multipliers, 'Missing farkas certificate on pure-LRA UNSAT');
  const byLabel = new Map(assertions.map((a) => [a.label, a.formula]));
  const coreSet = new Set(res.core);

  const termLin = (t: Term): { coeffs: Map<string, Rat>; c: Rat } => {
    switch (t.kind) {
      case 'const': return { coeffs: new Map(), c: qNorm(t.value.num, t.value.den) };
      case 'var': {
        assert.equal(t.sort, 'real', 'Non-real var in Farkas check');
        return { coeffs: new Map([[t.name, qNorm(1n)]]), c: qNorm(0n) };
      }
      case 'add': {
        const m = new Map<string, Rat>(); let c = qNorm(0n);
        for (const a of t.args) {
          const e = termLin(a);
          for (const [k, v] of e.coeffs) m.set(k, qAdd(m.get(k) ?? qNorm(0n), v));
          c = qAdd(c, e.c);
        }
        return { coeffs: m, c };
      }
      case 'sub': {
        const l = termLin(t.left), r = termLin(t.right);
        for (const [k, v] of r.coeffs) l.coeffs.set(k, qSub(l.coeffs.get(k) ?? qNorm(0n), v));
        return { coeffs: l.coeffs, c: qSub(l.c, r.c) };
      }
      case 'neg': {
        const e = termLin(t.arg);
        const m = new Map<string, Rat>();
        for (const [k, v] of e.coeffs) m.set(k, qNeg(v));
        return { coeffs: m, c: qNeg(e.c) };
      }
      case 'scale': {
        const e = termLin(t.arg);
        const s = qNorm(t.k.num, t.k.den);
        const m = new Map<string, Rat>();
        for (const [k, v] of e.coeffs) m.set(k, qMul(s, v));
        return { coeffs: m, c: qMul(s, e.c) };
      }
      default: throw new Error('Non-LRA term in Farkas check');
    }
  };

  const sumCoeffs = new Map<string, Rat>();
  let sumConst = qNorm(0n);
  let strictPositiveUsed = false;

  for (const [lbl, rawMult] of Object.entries(res.farkas.multipliers)) {
    assert.ok(byLabel.has(lbl), `Farkas references unknown label '${lbl}'`);
    const y = assertNormalized(rawMult, `farkas[${lbl}]`);
    if (y.num === 0n) continue;
    assert.ok(coreSet.has(lbl), `Non-zero Farkas label '${lbl}' missing from core`);

    const f = byLabel.get(lbl)!;
    assert.equal(f.kind, 'cmp');
    const l = termLin(f.left), r = termLin(f.right);
    const L = new Map<string, Rat>(l.coeffs);
    for (const [k, v] of r.coeffs) L.set(k, qSub(L.get(k) ?? qNorm(0n), v));
    const lc = qSub(l.c, r.c);

    let sign = 1n;
    if (f.op === '<=' || f.op === '<') sign = 1n;
    else if (f.op === '>=' || f.op === '>') sign = -1n;
    else if (f.op === '=') sign = 1n;
    else assert.fail(`Unexpected op ${f.op} in pure-LRA`);

    if (f.op !== '=') assert.ok(y.num >= 0n, `Negative Farkas multiplier ${qKey(y)} on inequality '${lbl}'`);
    if ((f.op === '<' || f.op === '>') && y.num > 0n) strictPositiveUsed = true;

    const eff = qMul(y, qNorm(sign));
    for (const [k, v] of L) sumCoeffs.set(k, qAdd(sumCoeffs.get(k) ?? qNorm(0n), qMul(eff, v)));
    sumConst = qAdd(sumConst, qMul(eff, lc));
  }

  for (const [k, v] of sumCoeffs) {
    assert.equal(v.num, 0n, `Farkas variable '${k}' did not cancel: ${qKey(v)}`);
  }
  assert.ok(
    sumConst.num > 0n || (sumConst.num === 0n && strictPositiveUsed),
    `Farkas proof does not establish contradiction: const=${qKey(sumConst)}, strictUsed=${strictPositiveUsed}`
  );
}

const C = (n: bigint, d: bigint = 1n): Term => ({ kind: 'const', value: qNorm(n, d) });
const VR = (name: string): Term => ({ kind: 'var', name, sort: 'real' });
const VI = (name: string): Term => ({ kind: 'var', name, sort: 'int' });
const Add = (...args: Term[]): Term => ({ kind: 'add', args });
const Sub = (left: Term, right: Term): Term => ({ kind: 'sub', left, right });
const Neg = (arg: Term): Term => ({ kind: 'neg', arg });
const Sc = (k: Rat, arg: Term): Term => ({ kind: 'scale', k, arg });
const DivK = (arg: Term, d: bigint): Term => ({ kind: 'div_k', arg, d });
const ModK = (arg: Term, d: bigint): Term => ({ kind: 'mod_k', arg, d });
const ToInt = (arg: Term): Term => ({ kind: 'to_int', arg });
const IsInt = (arg: Term): Formula => ({ kind: 'is_int', arg });
const App = (fn: string, ...args: Term[]): Term => ({ kind: 'app', fn, args });
const Ite = (cond: Formula, then: Term, els: Term): Term => ({ kind: 'ite', cond, then, else: els });
const BV = (name: string): Formula => ({ kind: 'bvar', name });
const Not = (arg: Formula): Formula => ({ kind: 'not', arg });
const Or = (...args: Formula[]): Formula => ({ kind: 'or', args });
const Imp = (left: Formula, right: Formula): Formula => ({ kind: 'implies', left, right });
const BIte = (cond: Formula, then: Formula, els: Formula): Formula => ({ kind: 'b_ite', cond, then, else: els });
const Cmp = (op: '=' | '!=' | '<' | '<=' | '>' | '>=', left: Term, right: Term): Formula => ({ kind: 'cmp', op, left, right });

function runCheck(m: Mod, items: Array<{ label: string; formula: Formula }>): CheckResult {
  const s = new m.UfliraSolver();
  for (const it of items) s.assert(it.label, it.formula);
  return s.check();
}

function assertCoreValidUnsat(m: Mod, items: Array<{ label: string; formula: Formula }>, core: string[], requireCompactMax?: number) {
  const active = new Map(items.map((x) => [x.label, x]));
  assert.ok(core.length > 0, 'Empty core on non-trivial unsat');
  assert.equal(new Set(core).size, core.length, 'Duplicate labels in core');
  for (const lbl of core) assert.ok(active.has(lbl), `Unknown label '${lbl}' in core`);
  if (requireCompactMax !== undefined) {
    assert.ok(core.length <= requireCompactMax, `Core too bloated (${core.length} > ${requireCompactMax}): ${core.join(',')}`);
  }
  const verify = new m.UfliraSolver();
  for (const lbl of core) verify.assert(lbl, active.get(lbl)!.formula);
  assert.equal(verify.check().status, 'unsat', `Returned core is NOT unsatisfiable: ${core.join(',')}`);
}

interface TestCase { category: string; name: string; points: number; fn: (m: Mod) => void; }

const TESTS: TestCase[] = [
  // 1. Exact Rationals, Strict LRA, Beale Cycling & Farkas Certs (14 pts)
  {
    category: '1_Exact_LRA_Farkas',
    name: 'Rational norm + strict 0 < x < 10^-40 + strict Farkas (0 < 0)',
    points: 5,
    fn: (m) => {
      assert.deepEqual(m.rat(6n, -9n), { num: -2n, den: 3n });
      assert.deepEqual(m.rat(0n, -5n), { num: 0n, den: 1n });
      assert.throws(() => m.rat(1n, 0n));
      const tiny = qNorm(1n, 10n ** 40n);
      const sat = [
        { label: 'lb', formula: Cmp('>', VR('x'), C(0n)) },
        { label: 'ub', formula: Cmp('<', VR('x'), { kind: 'const', value: tiny }) },
      ];
      const rs = runCheck(m, sat);
      assert.equal(rs.status, 'sat');
      verifySatModel(sat, rs.model);

      const unsat = [
        { label: 'a', formula: Cmp('<', VR('x'), VR('y')) },
        { label: 'b', formula: Cmp('<', VR('y'), VR('z')) },
        { label: 'c', formula: Cmp('<=', VR('z'), VR('x')) },
        { label: 'noise', formula: Cmp('>=', VR('w'), C(999n)) },
      ];
      const ru = runCheck(m, unsat);
      verifyFarkasCert(unsat, ru);
      assert.ok(!ru.core.includes('noise'), 'Noise leaked into Farkas core');
    },
  },
  {
    category: '1_Exact_LRA_Farkas',
    name: 'Farkas signed equality & fractional weights',
    points: 4,
    fn: (m) => {
      const items = [
        { label: 'eq1', formula: Cmp('=', Add(Sc(qNorm(2n), VR('x')), Sc(qNorm(3n), VR('y'))), C(5n)) },
        { label: 'ge1', formula: Cmp('>=', VR('x'), C(2n)) },
        { label: 'gt1', formula: Cmp('>', VR('y'), C(1n, 3n)) },
      ];
      verifyFarkasCert(items, runCheck(m, items));
    },
  },
  {
    category: '1_Exact_LRA_Farkas',
    name: 'Beale 1955 cycling LP terminates (SAT at 5/4, Farkas UNSAT > 5/4)',
    points: 5,
    fn: (m) => {
      const obj = Add(Sc(qNorm(3n, 4n), VR('x1')), Sc(qNorm(-20n), VR('x2')), Sc(qNorm(1n, 2n), VR('x3')), Sc(qNorm(-6n), VR('x4')));
      const base = [
        { label: 'c1', formula: Cmp('<=', Add(Sc(qNorm(1n, 4n), VR('x1')), Sc(qNorm(-8n), VR('x2')), Sc(qNorm(-1n), VR('x3')), Sc(qNorm(9n), VR('x4'))), C(0n)) },
        { label: 'c2', formula: Cmp('<=', Add(Sc(qNorm(1n, 2n), VR('x1')), Sc(qNorm(-12n), VR('x2')), Sc(qNorm(-1n, 2n), VR('x3')), Sc(qNorm(3n), VR('x4'))), C(0n)) },
        { label: 'c3', formula: Cmp('<=', VR('x3'), C(1n)) },
        { label: 'n1', formula: Cmp('>=', VR('x1'), C(0n)) },
        { label: 'n2', formula: Cmp('>=', VR('x2'), C(0n)) },
        { label: 'n3', formula: Cmp('>=', VR('x3'), C(0n)) },
        { label: 'n4', formula: Cmp('>=', VR('x4'), C(0n)) },
      ];
      const satItems = [...base, { label: 'obj', formula: Cmp('>=', obj, C(5n, 4n)) }];
      const rSat = runCheck(m, satItems);
      assert.equal(rSat.status, 'sat');
      verifySatModel(satItems, rSat.model);

      const unsatItems = [...base, { label: 'obj', formula: Cmp('>', obj, C(5n, 4n)) }];
      verifyFarkasCert(unsatItems, runCheck(m, unsatItems));
    },
  },

  // 2. Integer Operators: Boute div_k / mod_k, to_int, is_int / !is_int (18 pts)
  {
    category: '2_Int_Operators',
    name: 'Boute Euclidean div_k/mod_k for all 4 sign combinations + div-by-zero throw',
    points: 7,
    fn: (m) => {
      assert.throws(() => runCheck(m, [{ label: 'z', formula: Cmp('=', DivK(VI('x'), 0n), C(0n)) }]));
      assert.throws(() => runCheck(m, [{ label: 'z', formula: Cmp('=', ModK(VI('x'), 0n), C(0n)) }]));
      const cases: Array<[bigint, bigint, bigint, bigint]> = [
        [7n, 3n, 2n, 1n],
        [-7n, 3n, -3n, 2n],
        [7n, -3n, -2n, 1n],
        [-7n, -3n, 3n, 2n],
      ];
      for (const [n, d, eq, er] of cases) {
        const sat = [
          { label: 'x', formula: Cmp('=', VI('x'), C(n)) },
          { label: 'q', formula: Cmp('=', DivK(VI('x'), d), C(eq)) },
          { label: 'r', formula: Cmp('=', ModK(VI('x'), d), C(er)) },
        ];
        const rs = runCheck(m, sat);
        assert.equal(rs.status, 'sat', `Expected SAT for ${n} / ${d} = (${eq}, ${er})`);
        verifySatModel(sat, rs.model);

        const bad = [
          { label: 'x', formula: Cmp('=', VI('x'), C(n)) },
          { label: 'q', formula: Cmp('!=', DivK(VI('x'), d), C(eq)) },
        ];
        assert.equal(runCheck(m, bad).status, 'unsat', `Expected UNSAT for ${n} div ${d} != ${eq}`);
      }
      const inv = [
        { label: 'q', formula: Cmp('=', DivK(VI('x'), -3n), C(-2n)) },
        { label: 'r', formula: Cmp('=', ModK(VI('x'), -3n), C(1n)) },
      ];
      const ri = runCheck(m, inv);
      assert.equal(ri.status, 'sat');
      verifySatModel(inv, ri.model);
      assert.deepEqual(ri.model.nums.x, qNorm(7n));
    },
  },
  {
    category: '2_Int_Operators',
    name: 'to_int floor semantics (-1/2 -> -1, 5/2 -> 2, 3 -> 3) & inverse range',
    points: 5,
    fn: (m) => {
      const checks: Array<[bigint, bigint, bigint]> = [
        [-1n, 2n, -1n],
        [5n, 2n, 2n],
        [3n, 1n, 3n],
        [-3n, 1n, -3n],
      ];
      for (const [num, den, expected] of checks) {
        const sat = [
          { label: 'a', formula: Cmp('=', VR('x'), C(num, den)) },
          { label: 'b', formula: Cmp('=', ToInt(VR('x')), C(expected)) },
        ];
        const rs = runCheck(m, sat);
        assert.equal(rs.status, 'sat');
        verifySatModel(sat, rs.model);

        const unsat = [
          { label: 'a', formula: Cmp('=', VR('x'), C(num, den)) },
          { label: 'b', formula: Cmp('!=', ToInt(VR('x')), C(expected)) },
        ];
        assert.equal(runCheck(m, unsat).status, 'unsat');
      }
      const badRange = [
        { label: 'a', formula: Cmp('=', ToInt(VR('x')), C(-2n)) },
        { label: 'b', formula: Cmp('>=', VR('x'), C(-1n)) },
      ];
      assert.equal(runCheck(m, badRange).status, 'unsat');
    },
  },
  {
    category: '2_Int_Operators',
    name: 'is_int and negated !is_int (strictly between consecutive integers)',
    points: 6,
    fn: (m) => {
      assert.equal(runCheck(m, [
        { label: 'a', formula: Not(IsInt(VR('x'))) },
        { label: 'b', formula: Cmp('=', VR('x'), C(0n)) },
      ]).status, 'unsat');

      const s1 = [
        { label: 'a', formula: Not(IsInt(VR('x'))) },
        { label: 'b', formula: Cmp('>=', VR('x'), C(0n)) },
        { label: 'c', formula: Cmp('<=', VR('x'), C(1n)) },
      ];
      const rs1 = runCheck(m, s1);
      assert.equal(rs1.status, 'sat');
      verifySatModel(s1, rs1.model);

      // a,b,k in Z, a - b = 2k, !is_int(a/2 + b/2) -> UNSAT
      const u1 = [
        { label: 'eq', formula: Cmp('=', Sub(VI('a'), VI('b')), Sc(qNorm(2n), VI('k'))) },
        { label: 'ni', formula: Not(IsInt(Add(Sc(qNorm(1n, 2n), VI('a')), Sc(qNorm(1n, 2n), VI('b'))))) },
      ];
      assert.equal(runCheck(m, u1).status, 'unsat');

      assert.equal(runCheck(m, [
        { label: 'ii', formula: IsInt(Sc(qNorm(1n, 3n), VI('x'))) },
        { label: 'lo', formula: Cmp('>=', VI('x'), C(1n)) },
        { label: 'hi', formula: Cmp('<=', VI('x'), C(2n)) },
      ]).status, 'unsat');

      const s2 = [
        { label: 'ii', formula: IsInt(VR('x')) },
        { label: 'lo', formula: Cmp('>', VR('x'), C(0n)) },
        { label: 'hi', formula: Cmp('<=', VR('x'), C(1n)) },
      ];
      const rs2 = runCheck(m, s2);
      assert.equal(rs2.status, 'sat');
      verifySatModel(s2, rs2.model);
      assert.deepEqual(rs2.model.nums.x, qNorm(1n));
    },
  },

  // 3. Unbounded & Large-Coefficient Diophantine Feasibility (20 pts)
  {
    category: '3_Diophantine_LIA',
    name: 'Unbounded single & coupled GCD-1 integer equalities (HNF required!)',
    points: 8,
    fn: (m) => {
      assert.equal(runCheck(m, [
        { label: 'e', formula: Cmp('=', Sub(Sc(qNorm(2n), VI('x')), Sc(qNorm(2n), VI('y'))), C(1n)) },
      ]).status, 'unsat');

      assert.equal(runCheck(m, [
        { label: 'e1', formula: Cmp('=', Add(VI('x'), VI('y')), Sc(qNorm(2n), VI('z'))) },
        { label: 'e2', formula: Cmp('=', Sub(VI('x'), VI('y')), Add(Sc(qNorm(2n), VI('w')), C(1n))) },
      ]).status, 'unsat');

      assert.equal(runCheck(m, [
        { label: 'e1', formula: Cmp('=', Add(Sc(qNorm(3n), VI('x')), Sc(qNorm(2n), VI('y')), VI('z')), C(0n)) },
        { label: 'e2', formula: Cmp('=', Add(Sc(qNorm(3n), VI('x')), Sc(qNorm(2n), VI('y')), Sc(qNorm(-2n), VI('z'))), C(1n)) },
      ]).status, 'unsat');

      const sat = [
        { label: 'e1', formula: Cmp('=', Add(VI('x'), VI('y')), Sc(qNorm(2n), VI('z'))) },
        { label: 'e2', formula: Cmp('=', Sub(VI('x'), VI('y')), Sc(qNorm(2n), VI('w'))) },
        { label: 'p', formula: Cmp('>=', VI('x'), C(3n)) },
      ];
      const rs = runCheck(m, sat);
      assert.equal(rs.status, 'sat');
      verifySatModel(sat, rs.model);
    },
  },
  {
    category: '3_Diophantine_LIA',
    name: 'Huge-coeff 10^12 parity & bounded-gap LIA (no naive enumeration!)',
    points: 6,
    fn: (m) => {
      const BIG = 10n ** 12n;
      assert.equal(runCheck(m, [
        { label: 'eq', formula: Cmp('=', Add(Sc(qNorm(BIG), VI('x')), Sc(qNorm(BIG + 2n), VI('y'))), C(BIG - 1n)) },
        { label: 'xlo', formula: Cmp('>=', VI('x'), C(0n)) },
        { label: 'xhi', formula: Cmp('<=', VI('x'), C(BIG)) },
        { label: 'ylo', formula: Cmp('>=', VI('y'), C(0n)) },
        { label: 'yhi', formula: Cmp('<=', VI('y'), C(BIG)) },
      ]).status, 'unsat');

      assert.equal(runCheck(m, [
        { label: 'eq', formula: Cmp('=', Add(Sc(qNorm(BIG), VI('x')), Sc(qNorm(BIG + 2n), VI('y'))), C(BIG - 1n)) },
      ]).status, 'unsat');
    },
  },
  {
    category: '3_Diophantine_LIA',
    name: 'R-SAT / Z-UNSAT triangle + mixed Int/Real boundary',
    points: 6,
    fn: (m) => {
      assert.equal(runCheck(m, [
        { label: 'c1', formula: Cmp('<=', Add(Sc(qNorm(2n), VI('x')), VI('y')), C(2n)) },
        { label: 'c2', formula: Cmp('<=', Add(Sc(qNorm(-2n), VI('x')), VI('y')), C(0n)) },
        { label: 'c3', formula: Cmp('>=', VI('y'), C(1n)) },
      ]).status, 'unsat');

      assert.equal(runCheck(m, [
        { label: 'eq', formula: Cmp('=', VI('x'), VR('y')) },
        { label: 'lo', formula: Cmp('>', VR('y'), C(0n)) },
        { label: 'hi', formula: Cmp('<', VR('y'), C(1n)) },
      ]).status, 'unsat');

      const ms = [
        { label: 'eq', formula: Cmp('=', VI('x'), VR('y')) },
        { label: 'lo', formula: Cmp('>', VR('y'), C(1n, 2n)) },
        { label: 'hi', formula: Cmp('<', VR('y'), C(3n, 2n)) },
      ];
      const rms = runCheck(m, ms);
      assert.equal(rms.status, 'sat');
      verifySatModel(ms, rms.model);
      assert.deepEqual(rms.model.nums.x, qNorm(1n));
      assert.deepEqual(rms.model.nums.y, qNorm(1n));
    },
  },

  // 4. Congruence Closure (EUF) (8 pts)
  {
    category: '4_Congruence_Closure',
    name: 'f^2(a)=a & f^3(a)=a => f(a)=a + multi-arg / 0-arg / rational constant norm',
    points: 8,
    fn: (m) => {
      const fcyc = [
        { label: 'f2', formula: Cmp('=', App('f', App('f', VR('a'))), VR('a')) },
        { label: 'f3', formula: Cmp('=', App('f', App('f', App('f', VR('a')))), VR('a')) },
        { label: 'ne', formula: Cmp('!=', App('f', VR('a')), VR('a')) },
      ];
      const r1 = runCheck(m, fcyc);
      assert.equal(r1.status, 'unsat');
      assertCoreValidUnsat(m, fcyc, r1.core, 3);

      assert.equal(runCheck(m, [
        { label: 'c1', formula: Cmp('!=', App('f', C(1n, 2n), VR('a')), App('f', C(2n, 4n), VR('b'))) },
        { label: 'c2', formula: Cmp('=', VR('a'), VR('b')) },
      ]).status, 'unsat');

      const sat = [
        { label: 's1', formula: Cmp('=', App('g', VR('x'), VR('y')), App('g', VR('z'), VR('w'))) },
        { label: 's2', formula: Cmp('!=', VR('x'), VR('z')) },
        { label: 's3', formula: Cmp('=', App('c0'), C(7n, 3n)) },
      ];
      const r2 = runCheck(m, sat);
      assert.equal(r2.status, 'sat');
      verifySatModel(sat, r2.model);
    },
  },

  // 5. Non-Convex EUF <-> LIRA Combination (20 pts)
  {
    category: '5_NonConvex_UFLIRA',
    name: 'Non-convex 1<=x<=2 & f(1)=0 & f(2)=0 & f(x)!=0 + 2-var f(x)+f(y)!=4',
    points: 8,
    fn: (m) => {
      const nc1 = [
        { label: 'lo', formula: Cmp('>=', VI('x'), C(1n)) },
        { label: 'hi', formula: Cmp('<=', VI('x'), C(2n)) },
        { label: 'f1', formula: Cmp('=', App('f', C(1n)), C(0n)) },
        { label: 'f2', formula: Cmp('=', App('f', C(2n)), C(0n)) },
        { label: 'ne', formula: Cmp('!=', App('f', VI('x')), C(0n)) },
      ];
      assert.equal(runCheck(m, nc1).status, 'unsat');

      const nc2 = [
        { label: 'xlo', formula: Cmp('>=', VI('x'), C(0n)) },
        { label: 'xhi', formula: Cmp('<=', VI('x'), C(2n)) },
        { label: 'ylo', formula: Cmp('>=', VI('y'), C(0n)) },
        { label: 'yhi', formula: Cmp('<=', VI('y'), C(2n)) },
        { label: 'sum', formula: Cmp('=', Add(VI('x'), VI('y')), C(2n)) },
        { label: 'f0', formula: Cmp('=', App('f', C(0n)), C(1n)) },
        { label: 'f1', formula: Cmp('=', App('f', C(1n)), C(2n)) },
        { label: 'f2', formula: Cmp('=', App('f', C(2n)), C(3n)) },
        { label: 'ne', formula: Cmp('!=', Add(App('f', VI('x')), App('f', VI('y'))), C(4n)) },
      ];
      assert.equal(runCheck(m, nc2).status, 'unsat');
    },
  },
  {
    category: '5_NonConvex_UFLIRA',
    name: '3-way split completeness SAT (must pick x=0 so f(x)=f(0)) + coincidental avoidance',
    points: 6,
    fn: (m) => {
      const s1 = [
        { label: 'xlo', formula: Cmp('>=', VI('x'), C(0n)) },
        { label: 'xhi', formula: Cmp('<=', VI('x'), C(1n)) },
        { label: 'f0', formula: Cmp('=', App('f', C(0n)), C(99n)) },
        { label: 'f1', formula: Cmp('=', App('f', C(1n)), C(0n)) },
        { label: 'eq', formula: Cmp('=', App('f', VI('x')), C(99n)) },
      ];
      const r1 = runCheck(m, s1);
      assert.equal(r1.status, 'sat');
      verifySatModel(s1, r1.model);
      assert.deepEqual(r1.model.nums.x, qNorm(0n));

      const s2 = [
        { label: 'a', formula: Cmp('!=', App('f', VR('x')), App('f', VR('y'))) },
        { label: 'b', formula: Cmp('>=', VR('x'), C(0n)) },
        { label: 'c', formula: Cmp('>=', VR('y'), C(0n)) },
        { label: 'd', formula: Cmp('!=', App('f', VR('y')), App('f', VR('z'))) },
        { label: 'e', formula: Cmp('=', VR('z'), C(0n)) },
      ];
      const r2 = runCheck(m, s2);
      assert.equal(r2.status, 'sat');
      verifySatModel(s2, r2.model);
    },
  },
  {
    category: '5_NonConvex_UFLIRA',
    name: '4-round Nelson-Oppen ping-pong + div_k/mod_k/to_int inside UF args',
    points: 6,
    fn: (m) => {
      const pp = [
        { label: 'p1', formula: Cmp('<=', VR('x1'), VR('y1')) },
        { label: 'p2', formula: Cmp('<=', VR('y1'), VR('x1')) },
        { label: 'p3', formula: Cmp('=', App('f', VR('x1')), VR('x2')) },
        { label: 'p4', formula: Cmp('=', App('f', VR('y1')), VR('y2')) },
        { label: 'p5', formula: Cmp('<=', VR('x2'), VR('z')) },
        { label: 'p6', formula: Cmp('<=', VR('z'), VR('x2')) },
        { label: 'p7', formula: Cmp('<=', VR('y2'), VR('w')) },
        { label: 'p8', formula: Cmp('<=', VR('w'), VR('y2')) },
        { label: 'p9', formula: Cmp('!=', App('g', VR('z')), App('g', VR('w'))) },
      ];
      assert.equal(runCheck(m, pp).status, 'unsat');

      assert.equal(runCheck(m, [
        { label: 'd', formula: Cmp('=', Sub(VI('x'), VI('y')), Sc(qNorm(6n), VI('k'))) },
        { label: 'ne', formula: Cmp('!=', App('f', ModK(VI('x'), 3n)), App('f', ModK(VI('y'), 3n))) },
      ]).status, 'unsat');

      assert.equal(runCheck(m, [
        { label: 'a', formula: Cmp('=', App('f', ToInt(VR('x'))), C(10n)) },
        { label: 'b', formula: Cmp('=', VR('x'), C(-1n, 2n)) },
        { label: 'c', formula: Cmp('!=', App('f', C(-1n)), C(10n)) },
      ]).status, 'unsat');
    },
  },

  // 6. ITE Lifting, Boolean Coupling & Incremental / Sort Hygiene (10 pts)
  {
    category: '6_ITE_Incremental_Cores',
    name: 'Nested ite/b_ite + disjunctive real pigeonhole scheduling',
    points: 5,
    fn: (m) => {
      const s1 = [
        { label: 'a', formula: Cmp('=', Ite(Cmp('<', VR('x'), C(0n)), Neg(VR('x')), VR('x')), C(5n)) },
        { label: 'b', formula: Cmp('<', VR('x'), C(0n)) },
        { label: 'c', formula: BIte(Cmp('=', VR('x'), C(-5n)), BV('ok'), { kind: 'bool', value: false }) },
        { label: 'd', formula: Imp(BV('ok'), Cmp('>', App('h', VR('x')), C(10n))) },
      ];
      const rs = runCheck(m, s1);
      assert.equal(rs.status, 'sat');
      verifySatModel(s1, rs.model);
      assert.deepEqual(rs.model.nums.x, qNorm(-5n));

      const sched: Array<{ label: string; formula: Formula }> = [];
      for (let i = 1; i <= 3; i++) {
        sched.push({ label: `lo${i}`, formula: Cmp('>=', VR(`s${i}`), C(0n)) });
        sched.push({ label: `hi${i}`, formula: Cmp('<=', Add(VR(`s${i}`), C(1n)), C(2n)) });
      }
      for (let i = 1; i <= 3; i++) {
        for (let j = i + 1; j <= 3; j++) {
          sched.push({
            label: `nd${i}${j}`,
            formula: Or(
              Cmp('<=', Add(VR(`s${i}`), C(1n)), VR(`s${j}`)),
              Cmp('<=', Add(VR(`s${j}`), C(1n)), VR(`s${i}`))
            ),
          });
        }
      }
      assert.equal(runCheck(m, sched).status, 'unsat');
    },
  },
  {
    category: '6_ITE_Incremental_Cores',
    name: 'push/pop sort restoration, conflicting sort error, non-mutating assumptions & compact core',
    points: 5,
    fn: (m) => {
      const s = new m.UfliraSolver();
      s.push();
      s.assert('ix', Cmp('=', VI('x'), C(2n)));
      assert.throws(() => s.assert('rx', Cmp('=', VR('x'), C(2n))), 'Must reject conflicting sort');
      s.pop();
      s.assert('rx', Cmp('=', VR('x'), C(1n, 2n)));
      assert.equal(s.check().status, 'sat');

      const rA = s.checkWithAssumptions([{ label: 'a1', formula: Cmp('>', VR('x'), C(1n)) }]);
      assert.equal(rA.status, 'unsat');
      assert.ok(rA.core.includes('rx') && rA.core.includes('a1'));
      assert.throws(() => s.checkWithAssumptions([{ label: 'rx', formula: Cmp('>', VR('x'), C(0n)) }]));
      assert.equal(s.check().status, 'sat');
      assert.throws(() => s.pop());

      const noisy: Array<{ label: string; formula: Formula }> = [];
      for (let i = 0; i < 15; i++) noisy.push({ label: `n_${i}`, formula: Cmp('>=', VR(`n${i}`), C(BigInt(i))) });
      noisy.push({ label: 'k1', formula: Cmp('<=', VR('a'), VR('b')) });
      noisy.push({ label: 'k2', formula: Cmp('<=', VR('b'), VR('a')) });
      noisy.push({ label: 'k3', formula: Cmp('!=', App('f', VR('a')), App('f', VR('b'))) });
      const rn = runCheck(m, noisy);
      assert.equal(rn.status, 'unsat');
      assertCoreValidUnsat(m, noisy, rn.core, 3);
    },
  },

  // 7. Randomized Soundness Fuzz (10 pts)
  {
    category: '7_Fuzz_Soundness',
    name: '30 randomized pure-LRA (model + Farkas verified)',
    points: 5,
    fn: (m) => {
      let seed = 0x2026cafe;
      const rand = () => {
        seed = (seed + 0x6d2b79f5) | 0;
        let t = Math.imul(seed ^ (seed >>> 15), 1 | seed);
        t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
        return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
      };
      const vars = ['x', 'y', 'z', 'w'];
      const ops: Array<'<=' | '<' | '>=' | '>' | '='> = ['<=', '<', '>=', '>', '='];
      for (let trial = 0; trial < 30; trial++) {
        const count = 4 + Math.floor(rand() * 5);
        const items: Array<{ label: string; formula: Formula }> = [];
        for (let i = 0; i < count; i++) {
          const kTerms = 1 + Math.floor(rand() * 3);
          const terms: Term[] = [];
          for (let j = 0; j < kTerms; j++) {
            const v = vars[Math.floor(rand() * vars.length)];
            const coef = qNorm(BigInt(Math.floor(rand() * 7) - 3), BigInt(1 + Math.floor(rand() * 3)));
            if (coef.num !== 0n) terms.push(Sc(coef, VR(v)));
          }
          if (terms.length === 0) terms.push(VR('x'));
          const rhs = qNorm(BigInt(Math.floor(rand() * 11) - 5), BigInt(1 + Math.floor(rand() * 2)));
          const op = ops[Math.floor(rand() * ops.length)];
          items.push({ label: `c${i}`, formula: Cmp(op, Add(...terms), { kind: 'const', value: rhs }) });
        }
        const res = runCheck(m, items);
        if (res.status === 'sat') verifySatModel(items, res.model);
        else verifyFarkasCert(items, res);
      }
    },
  },
  {
    category: '7_Fuzz_Soundness',
    name: '20 randomized QF_UFLIRA (mixed Int/Real + div/mod/to_int/UF)',
    points: 5,
    fn: (m) => {
      let seed = 0xfeedface;
      const rand = () => {
        seed = (seed + 0x6d2b79f5) | 0;
        let t = Math.imul(seed ^ (seed >>> 15), 1 | seed);
        t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
        return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
      };
      const iVars = ['i', 'j'];
      const rVars = ['r'];
      const rTerm = (): Term => {
        const pick = rand();
        if (pick < 0.30) return VI(iVars[Math.floor(rand() * iVars.length)]);
        if (pick < 0.48) return VR(rVars[0]);
        if (pick < 0.65) return App('f', VI(iVars[Math.floor(rand() * iVars.length)]));
        if (pick < 0.78) return ModK(VI(iVars[Math.floor(rand() * iVars.length)]), rand() < 0.5 ? 2n : -3n);
        if (pick < 0.88) return ToInt(VR(rVars[0]));
        return C(BigInt(Math.floor(rand() * 5) - 2), 1n);
      };
      const ops: Array<'=' | '!=' | '<' | '<=' | '>' | '>='> = ['=', '!=', '<', '<=', '>', '>='];
      for (let trial = 0; trial < 20; trial++) {
        const items: Array<{ label: string; formula: Formula }> = [];
        for (let i = 0; i < 5; i++) {
          const op = ops[Math.floor(rand() * ops.length)];
          const atom = Cmp(op, rTerm(), rTerm());
          const f = rand() < 0.2 ? Or(BV('p'), atom) : atom;
          items.push({ label: `u${i}`, formula: f });
        }
        const res = runCheck(m, items);
        if (res.status === 'sat') verifySatModel(items, res.model);
        else assertCoreValidUnsat(m, items, res.core);
      }
    },
  },
];

async function main() {
  if (process.argv[3] === '--count') {
    console.log(TESTS.length);
    return;
  }
  const onlyArg = process.argv.find((a) => a.startsWith('--only='));
  const onlyIdx = onlyArg ? Number(onlyArg.slice('--only='.length)) : null;

  const m: Mod = await import(targetUrl);
  let earned = 0, total = 0;
  const cat = new Map<string, { e: number; t: number }>();

  for (let i = 0; i < TESTS.length; i++) {
    if (onlyIdx !== null && i !== onlyIdx) continue;
    const tc = TESTS[i];
    total += tc.points;
    const cs = cat.get(tc.category) ?? { e: 0, t: 0 };
    cs.t += tc.points;
    try {
      tc.fn(m);
      earned += tc.points;
      cs.e += tc.points;
      console.log(`[PASS +${tc.points}] ${tc.category} :: ${tc.name}`);
    } catch (err: any) {
      console.log(`[FAIL  0/${tc.points}] ${tc.category} :: ${tc.name}`);
      console.log(`   -> ${String(err?.message ?? err).slice(0, 240)}`);
    }
    cat.set(tc.category, cs);
  }
  if (onlyIdx === null) {
    console.log('\n=== CATEGORY BREAKDOWN ===');
    for (const [k, v] of cat) console.log(`  ${k.padEnd(28)} ${v.e}/${v.t}`);
    console.log(`\nTOTAL SCORE: ${earned}/${total} (${((earned / total) * 100).toFixed(1)}%)`);
  }
  process.exitCode = earned === total ? 0 : 1;
}

main().catch((e) => {
  console.error('FATAL LOADER ERROR:', e);
  process.exit(2);
});
