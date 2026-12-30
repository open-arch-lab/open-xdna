"""Tasks of run.sby. tb/lib/formal/sbyflow.py describes the tables."""

PROOFS = {
    "rules": ["STARVE_COUNT", "STARVE_FORCE", "STARVE_RST_PORTS"],
}

BOUNDED = {}

COVERS = {
    "cover": (22, ["STARVE_*"]),
}

DEFINES = {
    "rules": ["NO_ENV_ASSUME"],
}
