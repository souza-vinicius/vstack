.PHONY: help validate test test-python test-ruby package-manus check

PYTHON ?= python3
PYTEST ?= pytest
RUBY ?= ruby

help: ## Show available targets
	@grep -E '^[a-zA-Z0-9_-]+:.*##' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*## "}; {printf "  %-16s %s\n", $$1, $$2}'

validate: ## Validate manifests, skills, links, and Hermes registration
	$(PYTHON) scripts/validate.py

test-python: ## Run Python unit tests (git-pr-autopilot + pr-review-triage)
	PYTHONDONTWRITEBYTECODE=1 $(PYTEST) -q tests/

test-ruby: ## Run Ruby collector tests (macos-maintenance)
	$(RUBY) skills/macos-maintenance/scripts/test_collectors.rb

test: test-python test-ruby ## Run all unit tests

package-manus: ## Build clean ZIP archives in dist/ for Manus upload
	$(PYTHON) scripts/install.py --target manus --zip

check: validate test ## Run all validation and tests (used by CI)
