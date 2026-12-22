# Open-XDNA verification entry points
SHELL := /bin/bash
.SHELLFLAGS := -eo pipefail -c
.ONESHELL:
.DEFAULT_GOAL := help

MODULE ?= smoke
OXD_TOOLS ?= $(HOME)/.local/share/open-xdna-tools
ISA_SPEC_DIR ?= ../docs/aie2-isa-spec
LIBERTY ?= /usr/local/share/yosys/liberty/nangate45/NangateOpenCellLibrary_typical.lib
PERIOD ?= 2.5
SEED ?= 1234
WAVES ?= 0

TB := tb/$(MODULE)
OUT := build/$(MODULE)
DESIGN_SOURCES := $(TB)/$(MODULE)_pkg.sv $(TB)/$(MODULE).sv
SIM_SOURCES := $(DESIGN_SOURCES) $(TB)/$(MODULE)_sva.sv $(TB)/$(MODULE)_tb.sv
export MODULE OXD_TOOLS ISA_SPEC_DIR LIBERTY PERIOD SEED WAVES FAULT
export DESIGN_SOURCES SIM_SOURCES OUT
export PYTHONDONTWRITEBYTECODE := 1

.PHONY: help tools tools-ready ready spec docs-check spec-test lint sim synth sta formal check check-negative clean
help:
	@echo "make tools          Install verified binaries, OpenSTA and the Python environment"
	echo "make spec           Regenerate module tables and SystemVerilog packages"
	echo "make docs-check     Verify docs, rules and generated files without regenerating"
	echo "make spec-test      Run generator and documentation checker regression tests"
	echo "make check          Check docs, scripts, lint, simulation, synthesis and timing"
	echo "make check-negative Verify six expected failures and their diagnostics"
	echo "make lint           Treat Verilator warnings as errors"
	echo "make sim            Run cocotb, bound assertions, DPI and coverage"
	echo "make synth / sta    Map to standard cells / report paths and fail on negative slack"
	echo "make formal         Prove exclusive grants to requesting lanes with SBY"
	echo "make clean          Remove build/"
	echo "MODULE=$(MODULE) SEED=$(SEED) WAVES=$(WAVES) (1 for FST) PERIOD=$(PERIOD) ns"
	echo "ISA_SPEC_DIR=$(ISA_SPEC_DIR) LIBERTY=$(LIBERTY) OXD_TOOLS=$(OXD_TOOLS)"
	echo "Artifacts in $(OUT)/. See scripts/setup_tools.sh for host prerequisites."

tools:
	@scripts/setup_tools.sh

tools-ready:
	@mkdir -p "$(OUT)"
	scripts/setup_tools.sh >"$(OUT)/tools.log" 2>&1 || { tail -30 "$(OUT)/tools.log"; exit 1; }

spec: tools-ready
	@source scripts/env.sh
	python -B scripts/gen_spec.py

docs-check: tools-ready
	@source scripts/env.sh
	python -B scripts/check_docs.py

spec-test: tools-ready
	@source scripts/env.sh
	python -B -m unittest discover -b -s scripts/tests

ready: tools-ready
	@test -f "$(TB)/$(MODULE).sv" || { echo "Unknown MODULE=$(MODULE)" >&2; exit 1; }

lint: ready
	@source scripts/env.sh
	# Public constants need no consumer in the standalone package check.
	verilator --lint-only -Wall -Wno-UNUSEDPARAM rtl/common/oxd_pkg.sv \
	    $(filter-out rtl/common/%,$(wildcard rtl/*/*_pkg.sv)) \
	    2>&1 | tee "$(OUT)/packages.log"
	verilator --lint-only -Wall --assert -Werror-USERFATAL --top-module $(MODULE)_tb \
	    $(LINT_FLAGS) $(SIM_SOURCES) 2>&1 | tee "$(OUT)/lint.log"

sim: ready
	@source scripts/env.sh
	ulimit -c 0
	# The cocotb runner starts a separate four-job Make process.
	env -u MAKEFLAGS python -B scripts/sim.py 2>&1 | tee "$(OUT)/sim.log"

synth: ready
	@source scripts/env.sh
	test -r "$(LIBERTY)" || { echo "Missing LIBERTY=$(LIBERTY)" >&2; exit 1; }
	yosys -Q -m slang -c scripts/synth.tcl >"$(OUT)/synth.log" 2>&1 || \
	    { tail -30 "$(OUT)/synth.log"; exit 1; }
	grep "Chip area for module" "$(OUT)/synth.log"

sta: synth
	@source scripts/env.sh
	sta -no_init -exit scripts/sta.tcl 2>&1 | tee "$(OUT)/sta.log"

formal: ready
	@source scripts/env.sh
	sby -f -d "$(OUT)/formal" "$(TB)/$(MODULE).sby"

check:
	@$(MAKE) -C "$(CURDIR)" --no-print-directory -j4 -k lint sim sta docs-check spec-test

check-negative: ready
	@source scripts/env.sh
	python -B "$(TB)/negative.py"

clean:
	@if [[ -d build ]]; then rm -r -- build; fi
