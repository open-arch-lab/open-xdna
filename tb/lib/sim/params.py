"""Read a selected parameter from the make environment."""
import os


def parameter_value(name, default):
    for item in os.environ.get("PARAMS", "").split():
        key, _, value = item.partition("=")
        if key == name and value:
            return int(value, 0)
    return default
