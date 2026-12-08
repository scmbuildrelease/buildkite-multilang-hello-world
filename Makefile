# Buildkite Feature Showcase — local entry points.
#
# Every target runs real commands on this machine. Targets that exercise
# Buildkite-only behaviour (artifacts, meta-data, annotations) run in
# "local mode": calls go to out/local-buildkite/ and are labelled [local-mode].
# Scheduling behaviour is a clearly labelled SIMULATION (simulator/).
#
#   make demo        full end-to-end local demonstration (~1-2 min warm)
#   make help        list targets

SHELL := /bin/bash
.SHELLFLAGS := -eu -o pipefail -c
.DEFAULT_GOAL := help

PYTHON   ?= python3
VENV     := .venv
VPY      := $(VENV)/bin/python
STEP     := scripts/demo_step.sh
SCRIPTS  := .buildkite/scripts
RELEASE_VERSION ?= 1.0.0
COMPONENTS = $(shell $(PYTHON) -c 'import json,subprocess,sys; print(" ".join(c["name"] for c in json.loads(subprocess.check_output([sys.executable, "scripts/discover_components.py"]))))')
TRIGGER_SLUG := buildkite-showcase-release

.PHONY: help venv check-env build test test-bazel test-tooling smoke integration pipeline \
        validate matrix simulate hooks failures cache-demo release report demo clean clean-all

help: ## Show this help
	@grep -E '^[a-z-]+:.*## ' $(MAKEFILE_LIST) | awk -F ':.*## ' '{printf "  \033[36m%-14s\033[0m %s\n", $$1, $$2}'

$(VPY): requirements-dev.txt
	$(PYTHON) -m venv $(VENV)
	$(VPY) -m pip install --quiet --disable-pip-version-check -r requirements-dev.txt
	@touch $(VPY)

venv: $(VPY) ## Create .venv with pinned dev dependencies (PyYAML)

check-env: ## Validate local tools (bazel, python, compiler, ...)
	$(PYTHON) scripts/check_environment.py

build: ## Build every Bazel target
	bazel build //...

test: test-bazel test-tooling ## Run all Bazel tests and all Python tooling tests

test-bazel: ## Bazel tests: C++, Java, Python unit tests + integration test
	bazel test //... --test_output=errors

test-tooling: venv ## Python tests for generator, validator, simulator, release tooling
	$(VPY) scripts/run_tooling_tests.py

smoke: ## Run every discovered binary with `bazel run`
	@for pkg in $(COMPONENTS); do scripts/smoke_test.sh $$pkg; done

integration: ## Cross-language integration test (Bazel tag: integration)
	bazel test --test_tag_filters=integration --test_output=errors //tests/...

pipeline: ## Generate the dynamic pipeline (dry run) and refresh committed snapshots
	@mkdir -p out/pipeline
	$(PYTHON) scripts/generate_pipeline.py --ignore-env --branch main --trigger-slug $(TRIGGER_SLUG) \
	    --output .buildkite/generated/pipeline.main.yml
	$(PYTHON) scripts/generate_pipeline.py --ignore-env --branch feature/example \
	    --output .buildkite/generated/pipeline.feature-branch.yml
	$(PYTHON) scripts/generate_pipeline.py --output out/pipeline/generated.yml
	$(PYTHON) scripts/generate_pipeline.py --format json --output out/pipeline/generated.json
	$(PYTHON) scripts/generate_pipeline.py --ignore-env --branch main --trigger-slug $(TRIGGER_SLUG) --explain

validate: venv ## Validate every pipeline file (+ buildkite-agent dry run if installed)
	$(SCRIPTS)/validate_pipelines.sh

matrix: ## Expand the test matrix and run every cell locally
	$(PYTHON) scripts/expand_matrix.py --run

simulate: ## Agent scheduling SIMULATION + hook lifecycle SIMULATION
	$(SCRIPTS)/simulate.sh
	scripts/simulate_job_lifecycle.sh
	scripts/simulate_job_lifecycle.sh --fail

failures: ## Run every failure scenario for real and check the retry decisions
	$(PYTHON) scripts/failure_demo.py

cache-demo: ## Measure Bazel cold / warm / incremental / disk-cache builds
	$(PYTHON) scripts/bazel_cache_demo.py

release: ## Package -> verify (download) -> simulated approval -> simulated release
	@# A fresh Buildkite build has no artifacts; start the local store empty too.
	rm -rf out/local-buildkite
	$(SCRIPTS)/package_release.sh
	$(SCRIPTS)/validate_artifacts.sh
	@echo "[local-mode] simulating the input + block steps: release-version=$(RELEASE_VERSION)"
	$(PYTHON) scripts/bk.py meta-data set release-version "$(RELEASE_VERSION)"
	$(PYTHON) scripts/bk.py meta-data set release-channel staging
	$(PYTHON) scripts/bk.py meta-data set release-notes "Local demo release"
	$(SCRIPTS)/release.sh
	@echo "--- extracted release contents"
	@tar -tzvf dist/*.tar.gz

report: ## Generate the final report / annotation from collected evidence
	$(PYTHON) scripts/generate_report.py

demo: venv ## Full local demonstration (runs the same step scripts the pipeline uses)
	@rm -rf out/local-buildkite out/report dist
	@echo "Buildkite Feature Showcase - LOCAL DEMO (no Buildkite account, agents or cloud resources used)"
	$(STEP) validate-environment "1. Environment validation"        $(PYTHON) scripts/check_environment.py
	@for pkg in $(COMPONENTS); do \
	    $(STEP) build-$$pkg "2. Bazel build //$$pkg/..."          $(SCRIPTS)/bazel_build.sh $$pkg; \
	done
	$(STEP) bazel-tests "3. Bazel tests (bazel test //...)"        bazel test //... --test_output=errors
	$(STEP) integration-tests "4a. Integration tests"               $(SCRIPTS)/integration_tests.sh
	$(STEP) smoke-tests "4b. Smoke tests"                           $(MAKE) --no-print-directory smoke
	$(STEP) generate-pipeline "5. Dynamic pipeline generation"      $(SCRIPTS)/bootstrap.sh
	$(STEP) validate-pipelines "6. Pipeline validation"             $(SCRIPTS)/validate_pipelines.sh
	$(STEP) tooling-tests "6b. Tooling tests, shard 1 of 2"         env BUILDKITE_PARALLEL_JOB=0 BUILDKITE_PARALLEL_JOB_COUNT=2 $(VPY) scripts/run_tooling_tests.py
	$(STEP) tooling-tests "6b. Tooling tests, shard 2 of 2"         env BUILDKITE_PARALLEL_JOB=1 BUILDKITE_PARALLEL_JOB_COUNT=2 $(VPY) scripts/run_tooling_tests.py
	$(STEP) test-matrix "7. Matrix expansion + execution"           $(PYTHON) scripts/expand_matrix.py --run
	$(STEP) scheduler-simulation "8. Agent scheduling SIMULATION"   $(SCRIPTS)/simulate.sh
	$(STEP) hook-lifecycle "8b. Hook lifecycle SIMULATION"          scripts/simulate_job_lifecycle.sh
	$(STEP) retry-demo "9. Retry and failure scenarios"             $(PYTHON) scripts/failure_demo.py
	$(STEP) bazel-cache-diagnostics "10. Bazel cache demonstration" $(PYTHON) scripts/bazel_cache_demo.py
	$(STEP) package-release "11. Release packaging"                 $(SCRIPTS)/package_release.sh
	$(STEP) validate-artifacts "12. Artifact download + checksum validation" $(SCRIPTS)/validate_artifacts.sh
	@echo "[local-mode] simulating the input + block steps: release-version=$(RELEASE_VERSION)"
	@$(PYTHON) scripts/bk.py meta-data set release-version "$(RELEASE_VERSION)"
	@$(PYTHON) scripts/bk.py meta-data set release-channel staging
	@$(PYTHON) scripts/bk.py meta-data set release-notes "Local demo release"
	$(STEP) release-simulated "12b. Simulated release"              $(SCRIPTS)/release.sh
	$(STEP) final-report "13. Final report"                         $(PYTHON) scripts/generate_report.py --fail-on-error
	@echo
	@echo "Demo complete. Key outputs:"
	@echo "  out/report/final-report.md       final report (annotation body)"
	@echo "  out/pipeline/generated.yml       dynamic pipeline (dry run)"
	@echo "  out/simulation/report.md         scheduling simulation"
	@echo "  out/failure-demo/summary.md      failure handling"
	@echo "  out/cache-demo/summary.md        Bazel cache measurements"
	@echo "  dist/                            release archive, manifest.json, SHA256SUMS, release-report.md"

clean: ## Remove demo outputs and Bazel outputs (keeps .venv)
	rm -rf out dist .cache
	bazel clean

clean-all: clean ## Also remove .venv
	rm -rf $(VENV)
