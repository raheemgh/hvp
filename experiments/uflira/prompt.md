# Task: Implement a Verified `QF_UFLIRA` SMT Solver (Mixed Integer & Real Arithmetic + Uninterpreted Functions + Euclidean `div`/`mod` + `to_int`/`is_int` + Non-Convex Combination + Certified Farkas Proofs)

Implement a single, self-contained TypeScript module (`uflira.ts`) with **zero imports and zero external dependencies** (standard ES globals only: `BigInt`, `Map`, `Set`, etc.).

Keep the code clean and concise so it comfortably fits within a standard model output cap (avoid verbose comments or redundant boilerplate).

---

## 1. Exact Public API

Export all of the following:

```ts
export interface Rat {
  readonly num: bigint;
  readonly den: bigint; // Invariant: den > 0n, gcd(|num|, den) === 1n, zero is { num: 0n, den: 1n }
}

export function rat(num: bigint, den?: bigint): Rat; // default den = 1n; throws Error if den === 0n

export type Sort = 'int' | 'real';

export type Term =
  | { kind: 'const'; value: Rat }
  | { kind: 'var'; name: string; sort: Sort } // if omitted/same var name used consistently, respect sort ('int' => integer value required!)
  | { kind: 'add'; args: Term[] }             // empty => 0
  | { kind: 'sub'; left: Term; right: Term }
  | { kind: 'neg'; arg: Term }
  | { kind: 'scale'; k: Rat; arg: Term }      // exact linear multiplication by rational constant k
  | { kind: 'div_k'; arg: Term; d: bigint }   // Boute Euclidean integer division by non-zero integer constant d
  | { kind: 'mod_k'; arg: Term; d: bigint }   // Boute Euclidean integer modulo by non-zero integer constant d
  | { kind: 'to_int'; arg: Term }             // mathematical floor(arg) ∈ ℤ
  | { kind: 'app'; fn: string; args: Term[] } // uninterpreted function over ℝ^k -> ℝ
  | { kind: 'ite'; cond: Formula; then: Term; else: Term };

export type Formula =
  | { kind: 'bool'; value: boolean }
  | { kind: 'bvar'; name: string }
  | { kind: 'not'; arg: Formula }
  | { kind: 'and'; args: Formula[] }          // empty => true
  | { kind: 'or'; args: Formula[] }           // empty => false
  | { kind: 'implies'; left: Formula; right: Formula }
  | { kind: 'iff'; left: Formula; right: Formula }
  | { kind: 'is_int'; arg: Term }             // true iff arg ∈ ℤ
  | { kind: 'cmp'; op: '=' | '!=' | '<' | '<=' | '>' | '>='; left: Term; right: Term }
  | { kind: 'b_ite'; cond: Formula; then: Formula; else: Formula };

export interface Model {
  bools: Record<string, boolean>;
  nums: Record<string, Rat>; // every active 'var' (for 'int' sort, den MUST be 1n!)
  /** Key format: `${fn}(${argRats.map(r => r.den === 1n ? `${r.num}` : `${r.num}/${r.den}`).join(',')})` */
  fns: Record<string, Rat>;
}

export interface FarkasCert {
  multipliers: Record<string, Rat>;
}

export type CheckResult =
  | { status: 'sat'; model: Model }
  | { status: 'unsat'; core: string[]; farkas?: FarkasCert };

export class UfliraSolver {
  push(): void;
  pop(): void; // throws Error if stack empty
  assert(label: string, formula: Formula): void; // throws Error if duplicate active label or conflicting sort for same var name
  check(): CheckResult;
  checkWithAssumptions(assumptions: Array<{ label: string; formula: Formula }>): CheckResult;
}
```

---

## 2. Exact Mathematical Semantics & Verification Requirements

### Exact Arbitrary-Precision Arithmetic
1. All numbers, pivots, witness models, Diophantine reductions, and Farkas multipliers must use **exact `BigInt` rational arithmetic** (no floating point!). Every `Rat` returned must be normalized (`den > 0n`, `gcd(|num|, den) === 1n`, zero is `0n/1n`).
2. Strict inequalities (`<`, `>`) over reals (e.g., $0 < x < 10^{-40}$ must return a concrete `Rat` strictly between `0` and $10^{-40}$) and degenerate/cycling LPs (e.g., Beale's 1955 cycling LP) must terminate cleanly.
3. For every `var` declared with `sort: 'int'`, any satisfying `model.nums[name]` MUST have `den === 1n`. Declaring the same `var` name with conflicting sorts across active assertions throws `Error`.

### Integer Operators (`div_k`, `mod_k`, `to_int`, `is_int`)
4. **Boute Euclidean `div_k` & `mod_k`** (throws `Error` if `d === 0n`; `arg` is required to evaluate to an integer in any valid model, i.e., `is_int(arg)`):
   - Uniquely defined by `arg = d * div_k(arg, d) + mod_k(arg, d)` AND **`0 <= mod_k(arg, d) < |d|`** for **all** `d != 0` (including negative `arg` and negative `d`!).
   - Examples: `(-7) div 3 = -3, (-7) mod 3 = 2`; `7 div (-3) = -2, 7 mod (-3) = 1`; `(-7) div (-3) = 3, (-7) mod (-3) = 2`.
5. **`to_int(arg)`**: mathematical floor — unique integer `k` satisfying `k <= arg < k + 1` (e.g., `to_int(-1/2) = -1`).
6. **`is_int(arg)`**: true iff `arg` is an exact integer (`den === 1n`). Negated `¬is_int(arg)` means `arg` is **strictly** between two consecutive integers (NOT merely unequal to one particular integer!).

### Unbounded & Large-Coefficient Integer Linear Feasibility
7. The solver must **terminate quickly and return exact answers** on:
   - Unbounded infeasible integer systems with **no** variable bounds (e.g., $2x - 2y = 1$ with $x, y \in \mathbb{Z}$; or systems where each individual equation has GCD 1 yet their linear combination is unsatisfiable over $\mathbb{Z}$, such as $x + y = 2z \land x - y = 2w + 1$).
   - Huge-coefficient Diophantine parity/GCD systems (e.g., $10^{12} x + (10^{12} + 2) y = 10^{12} - 1$ with $0 \le x, y \le 10^{12}$).
   - Integer systems that are `SAT` over $\mathbb{R}$ but `UNSAT` over $\mathbb{Z}$ (e.g., $2x + y \le 2 \land -2x + y \le 0 \land y \ge 1$ with $x, y \in \mathbb{Z}$).
   - Mixed `Int` + `Real` constraints (e.g., $x \in \mathbb{Z}, y \in \mathbb{R}, x = y, 0 < y < 1 \implies \text{unsat}$).

### Uninterpreted Functions & Non-Convex Theory Combination (`QF_UFLIRA`)
8. **Full Congruence Closure**: multi-arg, 0-arg, and nested uninterpreted functions (e.g., $f^2(a) = a \land f^3(a) = a \land f(a) \ne a \implies \text{unsat}$), including exact rational constant equivalence ($f(1/2) = f(2/4)$).
9. **Bi-directional `EUF` $\leftrightarrow$ `LIRA` combination** (including arithmetic inside UF arguments, UF terms inside inequalities/equalities/`to_int`/`is_int`/`div_k`/`mod_k`, and nested `ite`/`b_ite`):
   - Multi-round equality propagation between `EUF` and `LIRA`.
   - **Non-convex integer equality arrangement**: when integer variables are confined to finite ranges, the solver must discover **disjunctive** equalities to integers (e.g., $x \in \mathbb{Z} \land 1 \le x \le 2 \land f(1)=0 \land f(2)=0 \land f(x) \ne 0 \implies \text{unsat}$; and $x, y \in \mathbb{Z} \land 0 \le x, y \le 2 \land x+y=2 \land f(0)=1 \land f(1)=2 \land f(2)=3 \land f(x)+f(y) \ne 4 \implies \text{unsat}$).
   - **Coincidental equality avoidance in `SAT` models**: if `f(x) != f(y)` is asserted alongside `x >= 0, y >= 0`, the returned model MUST satisfy exact congruence (assign distinct values to `x` and `y`).

### Certified `SAT` Models, Certified `FarkasCert` Proofs & Incremental Cores
10. **`SAT` model soundness**: Every active `bvar`, numeric `var` (with `den === 1n` for `sort: 'int'`), and evaluated `app` term (keyed canonically) must appear in `model`, respect exact congruence, and make every active formula evaluate to `true`.
11. **Certified `FarkasCert` on pure-LRA `UNSAT`**: Whenever every active assertion (including assumptions) is a single `cmp` atom with `op` in `{'<=', '<', '>=', '>', '='}`, contains **only** `real`-sorted variables (no `int` vars!), and contains no `app`, `ite`, `div_k`, `mod_k`, `to_int`, `is_int`, or `!=`, an `unsat` result **MUST** include a valid `farkas: { multipliers }` certificate proving the contradiction:
    - Canonicalizing `L(x) = lhs - rhs` to `L(x) <= 0` (`<=`), `L(x) < 0` (`<`), `-L(x) <= 0` (`>=`), `-L(x) < 0` (`>`), `L(x) = 0` (`=`):
      - `multipliers[label] >= 0` for all inequality ops (`<=`, `<`, `>=`, `>`); arbitrary sign allowed for `=`.
      - $\sum_i y_i \cdot \text{canon\_lhs}_i$ has **all variable coefficients equal to `0`**, and either a **strictly positive** constant term (`> 0`), or constant term `0` with at least one strict atom (`<` or `>`) having `multipliers[label] > 0`.
      - Every label with non-zero multiplier appears in `core`.
12. **Incremental `push`/`pop`, `checkWithAssumptions`, & compact `core`**:
    - `pop()` restores exact prior assertions, active labels, and variable sort declarations with zero leaked state.
    - `checkWithAssumptions(assumptions)` throws `Error` on duplicate labels (with active stack or among assumptions) and leaves the base assertion stack unchanged.
    - Every `unsat` `core` is a deduplicated array of active labels (including assumption labels if used) whose conjunction alone is genuinely unsatisfiable (compact, excluding unrelated noise assertions).

### Output Requirement
Output ONLY the complete TypeScript code for `uflira.ts` inside a single ```ts code block, with no prose before or after.
