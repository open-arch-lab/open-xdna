#!/usr/bin/env bash
# Source in Bash. Keep the host compiler and libraries for the VPI executable.
OXD_TOOLS=$(realpath -m "${OXD_TOOLS:-$HOME/.local/share/open-xdna-tools}")
export OXD_TOOLS
export VIRTUAL_ENV="$OXD_TOOLS/venv"
export PATH="$VIRTUAL_ENV/bin:$OXD_TOOLS/bin:$OXD_TOOLS/oss-cad-suite/bin:$PATH"
unset PYTHONHOME VERILATOR_ROOT
