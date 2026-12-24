// Runs INSIDE the sandbox (node). Reads _job.json, evaluates candidate.js (CommonJS) on inputs in a vm context
// with a per-call timeout, writes _result.json. Same protocol as py_runner.py. No require/process in the context.
//
// The vm module is NOT a security boundary (production isolation is the WSL2 distro, spec 06 rule 25), but the cheap,
// well-known escape - reaching the host realm through an object that was created outside the context, e.g.
// `module.constructor.constructor('return process')()` - is closed here:
//  * the context object has a null prototype and EVERYTHING the candidate can touch (module, exports, console, the call
//    arguments, the results) is created INSIDE the context, so `x.constructor.constructor` is the context's own Function,
//    whose string code generation is disabled;
//  * arguments cross as a JSON string and results come back as a JSON string built inside the context, so the host never
//    runs candidate-controlled code (getters, toJSON) outside the per-call timeout;
//  * Error.prepareStackTrace is pinned to undefined: no call-site objects are handed to candidate code.
// Syntax is kept ES2019-compatible on purpose (distro nodejs packages can be old): no optional chaining.
'use strict';
const fs = require('fs');
const vm = require('vm');
const job = JSON.parse(fs.readFileSync('_job.json', 'utf8'));
const src = fs.readFileSync('candidate.js', 'utf8');
const ctx = vm.createContext(Object.create(null), { codeGeneration: { strings: false, wasm: false } });
const res = { load_error: null, outs: [], net_attempts: 0, violations: [] };
let ok = true;
function nameOf(e) {
  try { return String((e && e.name) || 'Error'); } catch (x) { return 'Error'; }
}
try {
  vm.runInContext(
    'var module = { exports: {} }; var exports = module.exports;' +
    'var console = { log: function () {}, error: function () {}, warn: function () {} };' +
    "Object.defineProperty(Error, 'prepareStackTrace', { value: undefined, writable: false, configurable: false });",
    ctx, { timeout: 2000 });
  new vm.Script(src, { filename: 'candidate.js' }).runInContext(ctx, { timeout: 2000 });
  const present = vm.runInContext('typeof (module.exports && module.exports[' + JSON.stringify(job.fn) + ']) === "function"', ctx, { timeout: 2000 });
  if (present !== true) { res.load_error = 'missing_function'; ok = false; }
} catch (e) { res.load_error = nameOf(e); ok = false; }
const timeoutMs = Math.round((job.case_timeout_s || 2) * 1000);
// One call, entirely inside the context. Returns 'O<json>' or 'E<error name>'. Output normalisation is the same as
// before: undefined -> null, NaN/Infinity -> {__float__: ...}, everything else through JSON.
const CALL = '(function () {' +
  'try {' +
  '  var r = module.exports[' + JSON.stringify(job.fn) + '].apply(null, JSON.parse(__args));' +
  '  if (typeof r === "number" && !isFinite(r)) return "O" + JSON.stringify({ __float__: isNaN(r) ? "nan" : (r > 0 ? "inf" : "-inf") });' +
  '  return "O" + String(JSON.stringify(r === undefined ? null : r));' +
  '} catch (e) {' +
  '  var n = "Error"; try { n = String((e && e.name) || "Error"); } catch (x) {}' +
  '  return "E" + n;' +
  '}' +
  '})()';
for (const inp of job.inputs) {
  if (!ok) { res.outs.push({ exc: 'LoadError' }); continue; }
  try {
    ctx.__args = JSON.stringify(inp.args || []);
    const text = vm.runInContext(CALL, ctx, { timeout: timeoutMs });
    if (typeof text !== 'string') { res.outs.push({ exc: 'Error' }); continue; }
    if (text.charAt(0) === 'E') res.outs.push({ exc: text.slice(1) });
    else res.outs.push({ ok: JSON.parse(text.slice(1)) });
  } catch (e) {
    res.outs.push({ exc: (e && e.code === 'ERR_SCRIPT_EXECUTION_TIMEOUT') ? 'Timeout' : nameOf(e) });
  }
}
fs.writeFileSync('_result.json', JSON.stringify(res));
