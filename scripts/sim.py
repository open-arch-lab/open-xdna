"""Build and run one module in a private directory, with a DPI bridge if present.

SEED selects the stimulus and the power-up values of the first run, which also
reports coverage. With SEEDS=N the same binary then runs with the next N - 1 seeds.
"""

import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from cocotb_tools.check_results import get_results
from cocotb_tools.runner import get_runner


def report_coverage(out):
    """Separate execution counts from signal transitions in the LCOV records."""
    def coverage(*args):
        subprocess.run(["verilator_coverage", "--annotate-min", "1", *args],
                       check=True, cwd=out)

    for kind in ("line", "branch"):
        coverage("--filter-type", kind, "--write", f"{kind}.dat", "coverage.dat")
    coverage("--write-info", "line.info", "line.dat", "branch.dat")
    coverage("--filter-type", "toggle", "--write-info", "toggle.info", "coverage.dat")
    sources = {Path(src).resolve() for src in os.environ["DESIGN_SOURCES"].split()}
    for kind, prefix in (("line", "DA:"), ("toggle", "BRDA:")):
        hits = []
        design = False
        for row in (out / f"{kind}.info").read_text().splitlines():
            if row.startswith("SF:"):
                design = Path(row[3:]) in sources
            if design and row.startswith(prefix):
                hits.append(int(row.split(",")[-1]) > 0)
        if not hits and kind == "line":     # the toggle points still show that the design was found
            print("DUT has no line coverage points, only continuous assignments")
            continue
        if not hits:
            sys.exit(f"No {kind} coverage points in design sources")
        print(f"DUT {kind} coverage {sum(hits)}/{len(hits)} ({100 * sum(hits) / len(hits):.1f}%)")


def simulate(top, tests, out, seed, work=None, waves=False):
    """Return the number of tests and failures of one run."""
    options = {}
    if work:
        work.mkdir(parents=True, exist_ok=True)
        options = {"test_dir": work, "log_file": work / "run.log", "extra_env": {"SEED": str(seed)}}
    try:
        return get_results(get_runner("verilator").test(
            hdl_toplevel=top, hdl_toplevel_lang="verilog", test_module=tests, build_dir=out,
            seed=seed, waves=waves, **options,
            # Registers power up with random values, so a missing reset shows.
            # Verilator takes 1 to 2**31 - 1 and treats 0 as "pick one".
            plusargs=["+verilator+rand+reset+2", f"+verilator+seed+{seed % 0x7FFFFFFF + 1}"],
        ))
    except SystemExit as exc:
        # The simulator ends the process when an assertion is fatal.
        if not work or not exc.code:
            raise
        return 1, 1


def replay(top, tests, out, seeds):
    # The runner puts the process environment above extra_env.
    os.environ.pop("SEED", None)
    os.environ["REPEAT"] = "1"
    with ThreadPoolExecutor(4) as pool:
        results = list(pool.map(
            lambda seed: simulate(top, tests, out, seed, out / f"seed_{seed}"), seeds))
    bad = [seed for seed, (count, failures) in zip(seeds, results) if not count or failures]
    print(f"Further seeds passed {len(seeds) - len(bad)}/{len(seeds)} ({seeds[0]} to {seeds[-1]})")
    if bad:
        sys.exit(f"Failed seeds {bad}, see {out}/seed_<n>/run.log")


def main():
    module = os.environ["MODULE"]
    tb = Path(os.environ["SIM_TB"]).resolve()
    # Only testbenches with a DPI bridge need the golden model headers.
    dpi = []
    if (tb / "model.cpp").is_file():
        include = Path(os.environ["ISA_SPEC_DIR"], "model/include").resolve()
        if not (include / "aie2/sync_stream_ops.hpp").is_file():
            sys.exit(f"Invalid ISA_SPEC_DIR: missing {include}/aie2/sync_stream_ops.hpp")
        dpi = ["-CFLAGS", f"-std=c++20 -I{include}", str(tb / "model.cpp")]
    params = dict(p.split("=") for p in os.environ.get("PARAMS", "").split())
    if os.environ.get("FAULT"):
        params["FAULT"] = os.environ["FAULT"]
    tests = sorted(p.stem for p in tb.glob("test_*.py"))
    if not tests:
        sys.exit(f"No test_*.py in {tb}")
    defines = dict(d.partition("=")[::2] for d in os.environ.get("DEFINES", "").split())
    out = Path(os.environ["OUT"], "sim").resolve()
    # Helpers shared by the testbenches of all modules, then those of the module.
    sys.path[:0] = [str(tb), str(Path("tb/lib/sim").resolve())]
    waves = os.environ["WAVES"] == "1"
    seed = int(os.environ["SEED"], 0)
    os.environ.pop("COCOTB_RANDOM_SEED", None)
    seeds = int(os.environ.get("SEEDS") or 1)
    if seeds < 1:
        sys.exit(f"SEEDS={seeds} selects no run")
    top = f"{module}_tb"
    runner = get_runner("verilator")
    build_log = out / "build.log"
    try:
        runner.build(
            sources=os.environ["SIM_SOURCES"].split(),
            hdl_toplevel=top,
            build_dir=out,
            clean=True,
            parameters={name: int(value, 0) for name, value in params.items()},
            defines={name: int(value or "1", 0) for name, value in defines.items()},
            build_args=[
                "--assert", "-Werror-USERFATAL", "--coverage-line", "--coverage-toggle",
                *dpi, *(["--trace-fst"] if waves else []),
            ],
            timescale=("1ns", "1ps"),
            waves=waves,
            log_file=build_log,
        )
    except subprocess.CalledProcessError:
        print(build_log.read_text()[-4000:], file=sys.stderr)
        raise
    count, failures = simulate(top, tests, out, seed, waves=waves)
    if not count or failures:
        sys.exit(f"cocotb: {failures} failed out of {count} tests")
    if waves and not (out / "dump.fst").stat().st_size:
        sys.exit("Empty FST trace")
    report_coverage(out)
    if seeds > 1:
        replay(top, tests, out, range(seed + 1, seed + seeds))


if __name__ == "__main__":
    main()
