#!/usr/bin/env bash
#
# Copyright (C) 2026 The OrangeFox Recovery Project
#
# SPDX-License-Identifier: GPL-3.0-only
#
# build_vendor_boot.sh - build the OrangeFox recovery ramdisk and merge it into
# the stock Lenovo TB311XU vendor_boot image.
#
# Run this from the root of a synced OrangeFox (fox_16.0) tree with this device
# tree at device/lenovo/TB311XU.  It is what the GitHub Actions workflow calls.
#
# Requires: an AOSP/OrangeFox tree, python3, lz4, the usual build packages.
#
set -eo pipefail

JOBS="${JOBS:-$(nproc)}"
OUT="out/target/product/TB311XU"
TREE="device/lenovo/TB311XU"
TOOL="$TREE/tools/vendor_boot_tool.py"

if [ ! -f build/envsetup.sh ]; then
	echo "E: run this script from the root of the OrangeFox tree" >&2
	exit 1
fi

echo "==> building the recovery ramdisk (vendorbootimage)"
export FOX_BUILD_DEVICE="TB311XU"
export FOX_VARIANT="${FOX_VARIANT:-crypto}"
export FOX_BUILD_TYPE="${FOX_BUILD_TYPE:-Beta}"

source build/envsetup.sh
lunch twrp_TB311XU-bp2a-eng || lunch twrp_TB311XU-eng

# soong_build is a Go program and takes ~8-10 GiB while it analyses the
# Android.bp files.  Bound its heap growth (GOMEMLIMIT is Go's soft memory
# limit, GOGC=50 makes it collect earlier) so a small runner without usable
# swap is not OOM-killed mid-analysis - GitHub reports that as
# "The operation was canceled", which looks like a cancelled build.
export GOGC="${GOGC:-25}"
export GOMEMLIMIT="${GOMEMLIMIT:-6GiB}"

mka vendorbootimage -j"${JOBS}"

echo "==> locating the built recovery ramdisk"
RAMDISK="$OUT/recovery/root"
if [ ! -d "$RAMDISK" ]; then
	echo "    recovery/root is missing, using the RECOVERY fragment of the built image"
	python3 "$TOOL" extract "$OUT/vendor_boot.img" -o "$OUT/built" --raw
	RAMDISK="$(ls "$OUT"/built/1_recovery_* | head -n 1)"
fi
echo "    $RAMDISK ($(du -sh "$RAMDISK" | cut -f1))"
test -e "$RAMDISK/system/bin/recovery" || test -e "$RAMDISK"

echo "==> repacking into the stock vendor_boot"
python3 "$TOOL" repack \
	--stock "$TREE/prebuilt/vendor_boot_stock.img" \
	--recovery-ramdisk "$RAMDISK" \
	--compress lz4 \
	--out "$OUT/vendor_boot_orangefox.img"

echo "==> verifying the result"
python3 "$TREE/tools/verify_vendor_boot.py" \
	--image "$OUT/vendor_boot_orangefox.img" \
	--stock "$TREE/prebuilt/vendor_boot_stock.img"

sha256sum "$OUT/vendor_boot_orangefox.img" | tee "$OUT/vendor_boot_orangefox.img.sha256"
echo
echo "DONE: $OUT/vendor_boot_orangefox.img"
