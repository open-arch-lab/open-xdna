"""Small named coverage registry used by pin-level simulations."""
import json
from pathlib import Path


class Coverage:
    def __init__(self, required):
        self.counts = {name: 0 for name in required}

    def hit(self, name, count=1):
        if name not in self.counts:
            raise KeyError(name)
        self.counts[name] += count

    def finish(self, path, extra=None, assertions=None):
        missing = [name for name, count in self.counts.items() if not count]
        if assertions:
            missing.extend(name for name, count in assertions.items() if not count)
        report = {"coverage": self.counts, "missing": missing}
        if assertions:
            report["assertions"] = assertions
        if extra:
            report.update(extra)
        Path(path).write_text(json.dumps(report, indent=4, sort_keys=True) + "\n")
        if missing:
            raise AssertionError(f"missing functional coverage: {missing}")
        return report
