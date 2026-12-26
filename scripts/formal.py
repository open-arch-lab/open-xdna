"""Run every .sby file of a module on the selected design sources.

These placeholders are replaced before SBY reads the file:
  @FILES@    design files, one per line, for the [files] section
  @SOURCES@  the same files by base name, for a read command in [script]
  @DEFINES@  -D options built from DEFINES
  @PARAMS@   -G options built from PARAMS, for read_slang with an explicit --top
Other paths in [files] are relative to the repository root.
"""

import os
import subprocess
import sys
from pathlib import Path


def main():
    design = os.environ["DESIGN_SOURCES"].split()
    values = {
        "@FILES@": "\n".join(design),
        "@SOURCES@": " ".join(Path(src).name for src in design),
        "@DEFINES@": " ".join(f"-D{d}" for d in os.environ.get("DEFINES", "").split()),
        "@PARAMS@": " ".join(f"-G {p}" for p in os.environ.get("PARAMS", "").split()),
    }
    jobs = os.environ.get("FORMAL_JOBS", "4")
    root = Path(os.environ["OUT"], "formal")
    root.mkdir(parents=True, exist_ok=True)
    scripts = sorted(Path(os.environ["FORMAL_TB"]).glob("*.sby"))
    if not scripts:
        sys.exit(f"No .sby file in {os.environ['FORMAL_TB']}")
    failed = []
    for script in scripts:
        text = script.read_text()
        for name, value in values.items():
            text = text.replace(name, value)
        # Without a job name SBY reads the configuration from standard input.
        result = subprocess.run(
            ["sby", "-f", "-j", jobs, "--prefix", str(root / script.stem)],
            input=text, text=True)
        if result.returncode:
            failed.append(script.name)
    if failed:
        sys.exit(f"Formal failed: {', '.join(failed)}")


if __name__ == "__main__":
    main()
