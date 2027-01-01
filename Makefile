SUITES = $(wildcard skills/*/tests)
HOOK_TESTS = $(filter-out test_pr_gate,$(basename $(notdir $(wildcard hooks/tests/test_*.py))))
# One target per class: run as one suite, these take longer than everything else together.
GATE_TESTS = $(addprefix test_pr_gate.,$(shell sed -n 's/^class \(Test[A-Za-z]*\).*/\1/p' hooks/tests/test_pr_gate.py))

.PHONY: check test validate test-mods install-hooks $(SUITES) $(HOOK_TESTS) $(GATE_TESTS)

check: test validate test-mods

test: $(SUITES) $(HOOK_TESTS) $(GATE_TESTS)

$(SUITES):
	python3 -m unittest discover -s $@

$(HOOK_TESTS) $(GATE_TESTS):
	cd hooks/tests && python3 -m unittest $@

validate:
	claude plugin validate .
	claude plugin validate plugins/md-review

test-mods:
	claude plugin test plugins/md-review

install-hooks:
	git config core.hooksPath .githooks
