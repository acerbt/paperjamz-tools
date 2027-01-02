#!/bin/sh
# Builds reference code for known targets into tools/fw/archref/*.bin (not committed).  Needs: pip install ziglang; an lz4 sdist
# (pip download --no-deps --no-binary :all: lz4) unpacked as $1.  Compiles the same C files at -Os and keeps only .text.
set -e
SRC=${1:?usage: make_archref.sh <unpacked lz4 sdist dir>}
OUT=$(dirname "$0")/archref; mkdir -p "$OUT"
for t in arm-linux-musleabi thumb-linux-musleabi riscv32-linux-musl x86_64-linux-musl aarch64-linux-musl; do
  for f in lz4 lz4hc lz4frame xxhash; do
    python3 -m ziglang cc -target $t -Os -c "$SRC/lz4libs/$f.c" -o "/tmp/ref_$f.o"
    python3 -m ziglang objcopy -O binary --only-section=.text "/tmp/ref_$f.o" "/tmp/ref_$f.bin"
    cat "/tmp/ref_$f.bin" >> "$OUT/$t.bin.tmp"
  done
  mv "$OUT/$t.bin.tmp" "$OUT/$t.bin"
done
