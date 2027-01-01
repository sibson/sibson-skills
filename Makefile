SUITES = hooks/tests skills/issue-next/tests skills/issue-triage/tests

.PHONY: check test validate test-mods install-hooks $(SUITES)

check: test validate

test: $(SUITES)

$(SUITES):
	python3 -m unittest discover -s $@

validate:
	claude plugin validate .
	claude plugin validate plugins/md-review

test-mods:
	claude plugin test plugins/md-review

install-hooks:
	git config core.hooksPath .githooks
