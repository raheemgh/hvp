# HVP v1.2 - local tasks. Run inside the project directory (use the venv: . .venv/bin/activate)
PY ?= python3

.PHONY: all test test-sandbox lint types spec data sim report clean

all: lint types spec test

test:            ## unit + integration tests (no network, ~2 min)
	$(PY) -m pytest -q --ignore=tests/test_sandbox_security.py

test-sandbox:    ## adversarial sandbox suite - RUN THIS INSIDE THE WSL2 DISTRO (B2/B2b)
	$(PY) -m pytest -q tests/test_sandbox_security.py

lint:
	ruff check src tests tools bench

types:
	mypy src

spec:            ## schemas, examples, patterns, parameters, doc references, manifest
	$(PY) tools/validate_spec.py

data:            ## build the fault-injection data by REAL execution (~40 s)
	PYTHONPATH=src $(PY) -m hvp.sim.build_data

sim:             ## full experiment suite (~25 min on one CPU); writes reports/results.json
	PYTHONPATH=src $(PY) -m hvp.sim.run_experiments 300 80

report:          ## render reports/FAULT_INJECTION.md from reports/results.json
	PYTHONPATH=src $(PY) -m hvp.sim.report

clean:
	rm -rf .pytest_cache .mypy_cache .ruff_cache **/__pycache__
