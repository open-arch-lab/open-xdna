#!/usr/bin/env bash
# Linux x86-64. Requires Python 3.12 with venv, curl, GNU Make, a C++20
# compiler, CMake, Bison, Flex, SWIG, and Tcl, Eigen3 and zlib headers.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
root=${OXD_TOOLS:-$HOME/.local/share/open-xdna-tools}
mkdir -p "$root"/{downloads,bin}
root=$(realpath "$root")
suite=oss-cad-suite-linux-x64-20260401.tgz
sta_rev=3b80c08c3daca543cb79fb560384a28efce1ca4e
jobs=6

fetch() {
    local url=$1 name=$2 hash=$3 file="$root/downloads/$2"
    if [[ -f $file ]] && echo "$hash  $file" | sha256sum --check --status; then
        return
    fi
    echo "Downloading $name"
    # Some archive servers do not support resuming partial downloads.
    local offset=()
    if [[ $name == "$suite" ]]; then
        offset=(--continue-at -)
    fi
    curl -qfsSL --proto '=https' --connect-timeout 30 --speed-time 90 --speed-limit 1024 \
        --retry 2 "${offset[@]}" "$url" -o "$file.part"
    if ! echo "$hash  $file.part" | sha256sum --check; then
        rm -f "$file.part"
        return 1
    fi
    mv "$file.part" "$file"
}

unpack() {
    local name=$1 dest=$2
    if [[ ! -e $dest/.$name.ok ]]; then
        mkdir -p "$dest"
        tar -xzf "$root/downloads/$name" --strip-components=1 -C "$dest"
        touch "$dest/.$name.ok"
    fi
}

if [[ $(uname -sm) != 'Linux x86_64' ]]; then
    echo 'The pinned binaries require Linux x86-64.' >&2
    exit 1
fi
if [[ ! -e "$root/oss-cad-suite/.$suite.ok" ]]; then
    fetch "https://github.com/YosysHQ/oss-cad-suite-build/releases/download/2026-04-01/$suite" \
        "$suite" 48a252acfb0256025a3847ba53dae75d973e7b9e4bdd439d1c5708c80420d6f9
    unpack "$suite" "$root/oss-cad-suite"
fi

# Public 45 nm SRAM timing models. Nangate45 comes without an SRAM compiler, so area
# and timing of the macros are estimates.
orfs=https://raw.githubusercontent.com/The-OpenROAD-Project/OpenROAD-flow-scripts
orfs+=/f9bdc76f68d186ba98c9f894121ea50f1a9da6e5/flow/platforms/nangate45/lib
fetch "$orfs/fakeram45_512x64.lib" fakeram45_512x64.lib \
    52bec9c35e3ed922459e336aa0e3f9a9e90c1caff6a6d9fff1743902e00e5dce
fetch "$orfs/fakeram45_1024x32.lib" fakeram45_1024x32.lib \
    713385b60a8e3b0268525b6f5b8ebfcf546f7ff4da2270c13c8b26feb9eb3418

venv="$root/venv"
req="$here/requirements.txt"
if [[ ! -x $venv/bin/cocotb-config ]] || ! cmp -s "$req" "$venv/.requirements"; then
    if [[ ! -x $venv/bin/pip ]]; then
        python3.12 -m venv "$venv"
    fi
    "$venv/bin/python" -m pip --disable-pip-version-check install --no-cache-dir \
        --require-hashes --only-binary=:all: --retries 2 -r "$req"
    cp "$req" "$venv/.requirements"
fi

# OpenSTA is absent from this suite. Build it with a private static CUDD.
cudd="$root/cudd-3.0.0"
if [[ ! -x $root/bin/sta || ! -e $root/.$sta_rev.ok ]]; then
    if [[ ! -f $cudd/lib/libcudd.a || ! -f $cudd/include/cudd.h ]]; then
        fetch https://codeload.github.com/ivmai/cudd/tar.gz/refs/tags/cudd-3.0.0 \
            cudd-3.0.0.tar.gz 5fe145041c594689e6e7cf4cd623d5f2b7c36261708be8c9a72aed72cf67acce
        unpack cudd-3.0.0.tar.gz "$cudd/src"
        (cd "$cudd/src" && ./configure --prefix="$cudd" --disable-shared &&
            make -j"$jobs" && make install)
    fi
    fetch "https://codeload.github.com/The-OpenROAD-Project/OpenSTA/tar.gz/$sta_rev" \
        "OpenSTA-$sta_rev.tar.gz" a3fa7957eaf8b16b186b1d1a58bce12bcb0de5081fd90ce1281910561f51c8f3
    sta="$root/OpenSTA-$sta_rev"
    unpack "OpenSTA-$sta_rev.tar.gz" "$sta"
    cmake -S "$sta" -B "$sta/build" -DCUDD_DIR="$cudd" -DCMAKE_BUILD_TYPE=Release \
        -DCMAKE_CXX_FLAGS_RELEASE="-O1 -DNDEBUG" -DFETCHCONTENT_FULLY_DISCONNECTED=ON
    cmake --build "$sta/build" --target sta --parallel "$jobs"
    install -m755 "$sta/build/sta" "$root/bin/sta"
    touch "$root/.$sta_rev.ok"
fi

export OXD_TOOLS="$root"
# shellcheck source=env.sh
source "$here/env.sh"
verilator --version
yosys -V
yosys -Q -m slang -p slang_version
sby --version
boolector --version
sta_version=$("$root/bin/sta" -version)
cocotb_version=$("$venv/bin/cocotb-config" --version)
echo "OpenSTA $sta_version"
echo "cocotb $cocotb_version"
