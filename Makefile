# Open-XDNA verification entry points
SHELL := /bin/bash
.SHELLFLAGS := -eo pipefail -c
.ONESHELL:
.DEFAULT_GOAL := help

MODULE ?= smoke
OXD_TOOLS ?= $(HOME)/.local/share/open-xdna-tools
ISA_SPEC_DIR ?= ../docs/aie2-isa-spec
LIBERTY ?= /usr/local/share/yosys/liberty/nangate45/NangateOpenCellLibrary_typical.lib
# Every SRAM macro is a file rtl/common/<name>.sv with the model and a Liberty file.
SRAM_LIBERTY := $(patsubst rtl/common/%.sv,$(OXD_TOOLS)/downloads/%.lib,$(wildcard rtl/common/fakeram45_*.sv))
PERIOD ?= 2.5
SEED ?= 1234
SEEDS ?= 1
PARAMS ?=
WAVES ?= 0
MUTANTS ?= all

TB := tb/$(MODULE)
# Every parameter set has its own output directory, for example WIDTH13_DEPTH4.
empty :=
OUT := build/$(MODULE)$(if $(strip $(PARAMS)),/$(subst =,,$(subst $(empty) $(empty),_,$(strip $(PARAMS)))))
# A module with a spec is a real design. Its simulation and formal environments
# are independent and never share files.
BLOCK := $(patsubst docs/spec/%/yaml/$(MODULE).yaml,%,$(wildcard docs/spec/*/yaml/$(MODULE).yaml))
ifneq ($(BLOCK),)
# Point RTL at another file to run the same checks on a stand-in or a mutant.
RTL ?= rtl/$(BLOCK)/$(MODULE).sv
SIM_TB := $(TB)/sim
FORMAL_TB := $(TB)/formal
DESIGN_SOURCES := $(shell MODULE=$(MODULE) python3 -B scripts/module_info.py sources $(RTL))
# Shared assertion modules are compiled with every module and act only where they are bound.
SIM_SOURCES := $(DESIGN_SOURCES) $(wildcard $(SIM_TB)/*_pkg.sv) $(wildcard tb/lib/sim/*.sv) \
    $(filter-out %_pkg.sv,$(wildcard $(SIM_TB)/*.sv))
# A module without a simulation environment has to be a placeholder whose outputs are constants.
# struct compares each of them with its reset value, so there is nothing to simulate and no path to time.
# Not every module has formal proofs.
CHECKS := lint $(if $(wildcard $(SIM_TB)),sim sta,constant) struct $(if $(wildcard $(FORMAL_TB)/*.sby),formal) docs-check spec-test
else
RTL := $(TB)/$(MODULE).sv
SIM_TB := $(TB)
FORMAL_TB := $(TB)
DESIGN_SOURCES := $(TB)/$(MODULE)_pkg.sv $(RTL)
SIM_SOURCES := $(DESIGN_SOURCES) $(TB)/$(MODULE)_sva.sv $(TB)/$(MODULE)_tb.sv
CHECKS := lint sim sta docs-check spec-test
endif
export MODULE OXD_TOOLS ISA_SPEC_DIR LIBERTY SRAM_LIBERTY PERIOD SEED SEEDS WAVES FAULT DEFINES PARAMS TASKS
export DESIGN_SOURCES SIM_SOURCES OUT SIM_TB FORMAL_TB
export PYTHONDONTWRITEBYTECODE := 1

.PHONY: help tools tools-ready ready spec integrate skeleton points plan docs-check spec-test lint dry sim synth constant sta struct formal check check-configs check-negative mutants clean
help:
	@echo "make tools          Install verified binaries, OpenSTA and the Python environment"
	echo "make spec           Regenerate module tables, SystemVerilog packages and integration modules"
	echo "make integrate      Write the RTL of an integration module from its connections for the first time"
	echo "make docs-check     Verify docs, rules and generated files without regenerating"
	echo "make spec-test      Run generator and documentation checker regression tests"
	echo "make check          Check docs, scripts, lint, simulation, synthesis and timing"
	echo "make check-configs  Run lint, sim, sta, struct and formal on every supported parameter set"
	echo "make check-negative Verify that injected faults fail with the right diagnostics"
	echo "make mutants        Check that each faulty version of the RTL is detected"
	echo "make lint           Treat Verilator warnings as errors, also in the formal checkers"
	echo "make skeleton       Write the files of a new verification environment, SIDE=sim or SIDE=formal for one."
	echo "                    SIDE=empty writes the module without behavior to build/, as RTL for make lint"
	echo "make points         List the test points of the spec, SIDE=formal checks that the environment covers them"
	echo "make plan           Check that the simulation plan covers every rule and every kind of bug"
	echo "make dry            Run the simulation environment with its model as the design, needs no RTL"
	echo "make sim            Run cocotb, bound assertions, DPI and coverage"
	echo "make synth / sta    Map to standard cells / report paths and fail on negative slack"
	echo "make struct         Check in the netlist that outputs come from registers"
	echo "make formal         Run the SBY proofs of the module"
	echo "make clean          Remove build/"
	echo "MODULE=$(MODULE) SEED=$(SEED) SEEDS=$(SEEDS) (seeds to simulate) WAVES=$(WAVES) (1 for FST) PERIOD=$(PERIOD) ns"
	echo "PARAMS='$(PARAMS)' (NAME=value, one parameter set, default values if empty)"
	echo "MUTANTS='$(MUTANTS)' ({all,sim,formal} and names of faulty versions, all of them if empty)"
	echo "RTL=$(RTL) DEFINES='$(DEFINES)' (names or NAME=value, for simulation and formal)"
	echo "TASKS='$(TASKS)' (tasks of make formal, the default ones if empty)"
	echo "COVER=0 leaves out the cover tasks of make formal and the coverage check of make sim"
	echo "PARTS=1 runs make sim with part 1 of the plan alone"
	echo "ONLY=<label> runs make sim with the directed traces whose label starts with it"
	echo "REUSE=1 lets make sim keep the binary if nothing that went into it has changed"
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

integrate: tools-ready
	@source scripts/env.sh
	python -B scripts/gen_spec.py --integrate $(MODULE)

docs-check: tools-ready
	@source scripts/env.sh
	python -B scripts/check_docs.py

spec-test: tools-ready
	@source scripts/env.sh
	python -B -m unittest discover -b -s scripts/tests

ready: tools-ready
	@test -f "$(RTL)" || { echo "MODULE=$(MODULE): missing $(RTL)" >&2; exit 1; }

skeleton: tools-ready
	@source scripts/env.sh
	python -B scripts/skeleton.py $(or $(SIDE),sim formal)

points: tools-ready
	@source scripts/env.sh
	python -B scripts/testpoints.py $(if $(SIDE),check $(SIDE),list)

plan: tools-ready
	@source scripts/env.sh
	python -B scripts/testplan.py check

lint: ready
	@source scripts/env.sh
	verilator --lint-only -Wall scripts/lint.vlt rtl/common/oxd_pkg.sv \
	    $(filter-out rtl/common/%,$(wildcard rtl/*/*_pkg.sv)) \
	    2>&1 | tee "$(OUT)/packages.log"
	verilator --lint-only -Wall --top-module $(MODULE) $(addprefix -G,$(PARAMS)) scripts/lint.vlt \
	    $(DESIGN_SOURCES) 2>&1 | tee "$(OUT)/design.log"
	# Signals stay whole, as in the simulation, so that a port that reads its own fields is a loop.
	verilator --lint-only -Wall --public-flat-rw --top-module $(MODULE) $(addprefix -G,$(PARAMS)) scripts/lint.vlt \
	    $(DESIGN_SOURCES) 2>&1 | tee "$(OUT)/design_flat.log"
	python -B scripts/formal.py lint 2>&1 | tee "$(OUT)/formal_lint.log"
	if [[ ! -f "$(SIM_TB)/$(MODULE)_tb.sv" ]]; then exit 0; fi
	verilator --lint-only -Wall --assert -Werror-USERFATAL --top-module $(MODULE)_tb \
	    $(LINT_FLAGS) $(addprefix -G,$(PARAMS)) $(addprefix +define+,$(DEFINES)) scripts/lint.vlt \
	    $(SIM_SOURCES) 2>&1 | tee "$(OUT)/lint.log"

dry: tools-ready
	@source scripts/env.sh
	python -B scripts/dry.py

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
	grep "Chip area for module" "$(OUT)/synth.log" || echo "No cells in module $(MODULE)"

constant: synth
	@if grep -q "Chip area for module" "$(OUT)/synth.log"; then
	    echo "MODULE=$(MODULE): there is no $(SIM_TB), so all outputs have to be constants" >&2; exit 1
	fi

# A parameter set may turn a module off. It then maps to no cells and has no path to time.
# The default set always has to have paths.
sta: synth
	@if [ -n "$(strip $(PARAMS))" ] && ! grep -q "Chip area for module" "$(OUT)/synth.log"; then
	    echo "No cells with $(strip $(PARAMS)), no path to time" | tee "$(OUT)/sta.log"; exit 0
	fi
	source scripts/env.sh
	export COMB_OUTPUTS="$$(python -B scripts/module_info.py comb)"
	export STATIC_INPUTS="$$(python -B scripts/module_info.py static)"
	sta -no_init -exit scripts/sta.tcl 2>&1 | tee "$(OUT)/sta.log"

struct: synth
	@source scripts/env.sh
	python -B scripts/check_reg_out.py 2>&1 | tee "$(OUT)/struct.log"

formal: ready
	@source scripts/env.sh
	# SBY would take its job slots from the calling Make and run one task at a time.
	env -u MAKEFLAGS python -B scripts/formal.py

check:
	@$(MAKE) -C "$(CURDIR)" --no-print-directory -j4 -k $(CHECKS)

check-configs: tools-ready
	@test -f "$(RTL)" || { echo "MODULE=$(MODULE): missing $(RTL)" >&2; exit 1; }
	source scripts/env.sh
	python -B scripts/configs.py

check-negative: ready
	@source scripts/env.sh
	# Only the stand-in and the script that selects a fault may know about faults.
	if grep -rnE 'FAULT|BUG_' $(SIM_TB) $(FORMAL_TB) --include='*.py' --include='*.sv' --include='*.sby' \
	    | grep -vE '/standin/|/negative\.py:|^tb/smoke/'; then
	    echo "MODULE=$(MODULE): test code must not refer to injected faults" >&2; exit 1
	fi
	# Environments that follow a plan have no faulty stand-in and no negative cases.
	for script in $(sort $(wildcard $(SIM_TB)/negative.py $(FORMAL_TB)/negative.py)); do
	    python -B "$$script"
	done

mutants: ready
	@source scripts/env.sh
	PYTHONPATH=scripts python -B "$(TB)/mutants.py" $(MUTANTS)

clean:
	@if [[ -d build ]]; then rm -r -- build; fi
