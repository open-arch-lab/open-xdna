# Open-XDNA

An open-source, synthesizable **SystemVerilog** hardware implementation, verification harness, and FPGA prototype inspired by the AMD XDNA / AIE2 spatial dataflow NPU architecture.

> **Disclaimer**: Independent open-source clean-room research implementation for academic study and architectural exploration. Not affiliated with or endorsed by AMD/Xilinx.

## Design Goals

1. **Synthesizable & Board-Agnostic RTL**: Clean SystemVerilog targeting Verilator simulation and FPGA implementation behind standard AXI4-MM / AXI4-Lite top-level interfaces.
2. **Oracle-Driven Verification**: Co-simulated against the open [aie2-isa-spec](https://github.com/open-arch-lab/aie2-isa-spec) C++20 golden reference model and binaries compiled by the open-source `IRON` / `mlir-aie` / `llvm-aie` (`Peano`) toolchain.
3. **Research Extensibility**: Modular dataflow backbone (`IT` / `MT` / `NoC` / `CP` / `CT`) enabling explicit multi-level DDR prefetch studies and pluggable lightweight dynamic NoC extensions.

## Directory Layout

- `rtl/common/`: Shared SystemVerilog packages, AXI4 / Stream / Lock interface definitions, and utility primitives.
- `rtl/ct/`: Compute Tile (progressive AIE2 ISA subset with parameterized vector/MAC width).
- `rtl/mt/`: Memory Tile (multi-bank SRAM, 3D/4D BD-chaining DMA, hardware locks, stream switch).
- `rtl/it/`: Interface / Shim Tile (Shim DMA, AXI4-MM DDR master bridge, configuration bus).
- `rtl/noc/`: On-chip Stream Switch (circuit + packet switching), Cascade, neighbor memory, and pluggable dynamic NoC extensions.
- `rtl/cp/`: Minimal open Command Processor (`insts.bin` / transaction dispatcher).
- `rtl/top/`: Board-agnostic Open-XDNA array top-level wrapper.
- `tb/`: Verilator / Cocotb testbenches and golden-model co-simulation harness.
- `fw/`: Open CP firmware and thin host runtime.
- `fpga/`: Target-specific FPGA board shells and constraints.
- `docs/`: Architecture and interface specifications (index: [`docs/README.md`](docs/README.md)).

## Reference Spec & Golden Model

This repository does **not** nest `aie2-isa-spec` as a git submodule. Pass `ISA_SPEC_DIR` when running ISA co-simulation (defaults to `../docs/aie2-isa-spec` when mounted inside the parent research workspace):

```bash
make ISA_SPEC_DIR=/path/to/aie2-isa-spec help
```

## License

Apache License 2.0. See [LICENSE](LICENSE).
