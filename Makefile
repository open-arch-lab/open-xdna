# Open-XDNA top-level build & verification entry points
ISA_SPEC_DIR ?= ../docs/aie2-isa-spec
BUILD_DIR    ?= build

.PHONY: help lint sim clean

help:
	@echo "Open-XDNA targets:"
	@echo "  make lint   - Run SystemVerilog lint (placeholder until RTL modules are added)"
	@echo "  make sim    - Run Verilator verification suite (placeholder)"
	@echo "  make clean  - Remove build artifacts"
	@echo "Variables:"
	@echo "  ISA_SPEC_DIR=$(ISA_SPEC_DIR)"

lint:
	@echo "No RTL modules added yet."

sim:
	@echo "No simulation targets added yet."

clean:
	rm -rf $(BUILD_DIR) obj_dir sim_build
