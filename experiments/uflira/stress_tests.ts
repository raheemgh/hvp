import { spawnSync } from 'node:child_process';

const file = process.argv[2] || './uflira_ref.ts';
const cases = [
  { name: 'impEq_HNF', exp: 'unsat', src: `
    s.assert('e1', Cmp('=', Add(VI('x'), VI('y')), Sc(rat(2n), VI('z'))));
    s.assert('e2', Cmp('<=', Sub(VI('x'), VI('y')), Add(Sc(rat(2n), VI('w')), C(1n))));
    s.assert('e3', Cmp('>=', Sub(VI('x'), VI('y')), Add(Sc(rat(2n), VI('w')), C(1n))));
  ` },
  { name: 'gcd_gap_3x6y', exp: 'unsat', src: `
    s.assert('e1', Cmp('<=', Add(Sc(rat(3n), VI('x')), Sc(rat(6n), VI('y'))), C(2n)));
    s.assert('e2', Cmp('>=', Add(Sc(rat(3n), VI('x')), Sc(rat(6n), VI('y'))), C(1n)));
  ` },
  { name: 'nonconvex_fg', exp: 'unsat', src: `
    s.assert('xlo', Cmp('>=', VI('x'), C(0n))); s.assert('xhi', Cmp('<=', VI('x'), C(2n)));
    s.assert('ylo', Cmp('>=', VI('y'), C(0n))); s.assert('yhi', Cmp('<=', VI('y'), C(2n)));
    s.assert('eq', Cmp('=', App('f', VI('x')), App('g', VI('y'))));
    s.assert('g0', Cmp('=', App('g', C(0n)), C(1n))); s.assert('g1', Cmp('=', App('g', C(1n)), C(2n))); s.assert('g2', Cmp('=', App('g', C(2n)), C(3n)));
    s.assert('f0', Cmp('=', App('f', C(0n)), C(10n))); s.assert('f1', Cmp('=', App('f', C(1n)), C(11n))); s.assert('f2', Cmp('=', App('f', C(2n)), C(12n)));
  ` },
  { name: 'toint_range_uf', exp: 'unsat', src: `
    s.assert('a', Cmp('=', App('f', ToInt(VR('x'))), C(1n)));
    s.assert('b', Cmp('>=', VR('x'), C(0n))); s.assert('c', Cmp('<', VR('x'), C(1n)));
    s.assert('d', Cmp('!=', App('f', C(0n)), C(1n)));
  ` },
  { name: 'divmod_neg4', exp: 'sat', src: `
    s.assert('a', Cmp('=', DivK(VI('x'), -4n), VI('y')));
    s.assert('b', Cmp('=', ModK(VI('x'), -4n), C(3n)));
    s.assert('c', Cmp('=', VI('y'), C(-2n)));
  ` },
  { name: 'hnf_3x3_unsat', exp: 'unsat', src: `
    s.assert('a', Cmp('=', Add(VI('a'), VI('b'), VI('c')), C(0n)));
    s.assert('b', Cmp('=', Add(VI('a'), Neg(VI('b')), VI('c')), C(2n)));
    s.assert('c', Cmp('=', Add(Sc(rat(2n), VI('a')), VI('b'), Neg(VI('c'))), C(0n)));
  ` },
  { name: 'hnf_3x3_sat', exp: 'sat', src: `
    s.assert('a', Cmp('=', Add(VI('a'), VI('b'), VI('c')), C(0n)));
    s.assert('b', Cmp('=', Add(VI('a'), Neg(VI('b')), VI('c')), C(2n)));
    s.assert('c', Cmp('=', Add(Sc(rat(2n), VI('a')), VI('b'), Neg(VI('c'))), C(1n)));
  ` },
  { name: 'isint_div2_parity', exp: 'unsat', src: `
    s.assert('e1', Cmp('=', Add(VI('x'), VI('y')), Sc(rat(2n), VI('z'))));
    s.assert('e2', { kind: 'not', arg: { kind: 'is_int', arg: Sc(rat(1n, 2n), Add(VI('x'), Neg(VI('y')))) } });
  ` },
];

for (const tc of cases) {
  const code = `
    import { UfliraSolver, rat } from '${file}';
    const C = (n: bigint, d: bigint = 1n) => ({ kind: 'const' as const, value: rat(n, d) });
    const VR = (name: string) => ({ kind: 'var' as const, name, sort: 'real' as const });
    const VI = (name: string) => ({ kind: 'var' as const, name, sort: 'int' as const });
    const Add = (...args: any[]) => ({ kind: 'add' as const, args });
    const Sub = (left: any, right: any) => ({ kind: 'sub' as const, left, right });
    const Neg = (arg: any) => ({ kind: 'neg' as const, arg });
    const Sc = (k: any, arg: any) => ({ kind: 'scale' as const, k, arg });
    const DivK = (arg: any, d: bigint) => ({ kind: 'div_k' as const, arg, d });
    const ModK = (arg: any, d: bigint) => ({ kind: 'mod_k' as const, arg, d });
    const ToInt = (arg: any) => ({ kind: 'to_int' as const, arg });
    const App = (fn: string, ...args: any[]) => ({ kind: 'app' as const, fn, args });
    const Cmp = (op: any, left: any, right: any) => ({ kind: 'cmp' as const, op, left, right });
    const s = new UfliraSolver();
    ${tc.src}
    console.log(s.check().status);
  `;
  const r = spawnSync('npx', ['tsx', '-e', code], { timeout: 8000, encoding: 'utf8' });
  const got = r.error && (r.error as NodeJS.ErrnoException).code === 'ETIMEDOUT' ? 'TIMEOUT' : (r.stdout || r.stderr).trim();
  console.log(got === tc.exp ? 'PASS' : 'FAIL', tc.name.padEnd(20), `exp=${tc.exp.padEnd(5)} got=${got.slice(0, 80)}`);
}
