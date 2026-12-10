#!/usr/bin/env bash
#
# Copyright (C) 2026 The OrangeFox Recovery Project
#
# SPDX-License-Identifier: GPL-3.0-only
#
# selftest.sh - prove that vendor_boot_tool.py can unpack the stock image,
# rebuild the recovery ramdisk and repack a bootable vendor_boot *before* a
# multi-hour AOSP build is started.
#
# Requires: python3, lz4, cpio
#
set -euo pipefail

HERE="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
DEVICE_DIR="$(cd -- "$HERE/.." && pwd -P)"
STOCK="$DEVICE_DIR/prebuilt/vendor_boot_stock.img"
TOOL="$HERE/vendor_boot_tool.py"
VERIFY="$HERE/verify_vendor_boot.py"

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

echo "==> stock vendor_boot: $STOCK"
python3 "$TOOL" info "$STOCK" | head -12

echo "==> unpacking"
python3 "$TOOL" extract "$STOCK" -o "$WORK/unpacked" >/dev/null

echo "==> rebuilding the recovery ramdisk from the unpacked cpio tree"
mkdir -p "$WORK/root"
( cd "$WORK/root" && cpio -idmu --no-absolute-filenames --quiet < "$WORK/unpacked/1_recovery_recovery.cpio" )
echo "    $(find "$WORK/root" | wc -l) filesystem entries"

echo "==> repacking, keeping the stock PLATFORM fragment"
# --keep-platform is what the real build uses: slot 1 is first stage init's
# vendor ramdisk and is unpacked on every boot, so a recovery ramdisk must only
# ever replace slot 2.
python3 "$TOOL" repack --stock "$STOCK" \
    --recovery-ramdisk "$WORK/root" \
    --keep-platform \
    --compress lz4 \
    --out "$WORK/vendor_boot_repacked.img"

echo "==> verifying the image structure"
# --skip-content: this self test repacks the *stock* ramdisk, which has no
# OrangeFox libraries (no libchrome.so), so only the image structure - header,
# fragment table, AVB footer - can be judged here.  The content requirements
# are checked by the real build against the real ramdisk.
set +e
python3 "$VERIFY" --image "$WORK/vendor_boot_repacked.img" --stock "$STOCK" --skip-content \
    > "$WORK/verify.txt" 2>&1
verify_rc=$?
set -e
grep -E '^(image:|  ok|  skip|  FAIL|  \.\.\.|.*problem)' "$WORK/verify.txt" || true
if [ "$verify_rc" -ne 0 ]; then
    echo "E: the repacked image does not verify (rc=$verify_rc)" >&2
    exit 1
fi

echo
echo "SELF TEST PASSED"
