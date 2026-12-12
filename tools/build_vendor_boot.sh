#!/usr/bin/env bash
#
# Copyright (C) 2026 The OrangeFox Recovery Project
#
# SPDX-License-Identifier: GPL-3.0-only
#
# build_vendor_boot.sh - build the OrangeFox recovery ramdisk and merge it into
# the stock Lenovo TB311XU vendor_boot image.
#
# Run this from the root of a synced OrangeFox (fox_12.1, via orangefox_sync.sh)
# tree with this device tree at device/lenovo/TB311XU.  It is what the GitHub
# Actions workflow calls.
#
# Requires: an AOSP/OrangeFox tree, python3, lz4, the usual build packages.
#
set -eo pipefail

JOBS="${JOBS:-$(nproc)}"
# Do NOT define OUT (or OUT_DIR) here: envsetup.sh exports its own OUT for the
# product, and a stale value of ours would be inherited as OUT_DIR, which makes
# the whole tree land in out/target/product/TB311XU/target/product/TB311XU.
# lunch sets ANDROID_PRODUCT_OUT instead; use that below.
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

# OrangeFox patches envsetup.sh so that it ends with orangefox_envsetup,
# whose last statement is a "[ -s .../xsd/vts/Android.mk ] && echo" test.
# When that file is absent or empty the sourced file returns 1, and under
# "set -e" the build dies silently right after vendorsetup prints
# "Detected build device". Tolerate the exit status of the source.
set +e
source build/envsetup.sh
envsetup_rc=$?
set -e
echo "==> envsetup.sh returned $envsetup_rc (ignored)"

if ! type lunch >/dev/null 2>&1; then
	echo "E: envsetup.sh did not define lunch()" >&2
	exit 1
fi

# fox_12.1 parses "product-variant", so the plain -eng combo is the one it
# accepts (see the note in AndroidProducts.mk about the bp2a spelling).
set +e
lunch twrp_TB311XU-eng
lunch_rc=$?
if [ "$lunch_rc" -ne 0 ]; then
	lunch twrp_TB311XU-userdebug
	lunch_rc=$?
fi
set -e
OUT="${ANDROID_PRODUCT_OUT:-out/target/product/TB311XU}"
echo "==> lunch rc=$lunch_rc TARGET_PRODUCT=${TARGET_PRODUCT:-<unset>} OUT=$OUT"
if [ "$lunch_rc" -ne 0 ]; then
	echo "E: lunch failed for twrp_TB311XU" >&2
	exit 1
fi

# soong_build is a Go program and takes ~8-12 GiB while it analyses the build
# files.  Leave GOGC at its default: capping it hard makes the collector run
# continuously over a heap it cannot shrink, and the build then stops making
# progress without ever failing.  GOMEMLIMIT is a soft ceiling that keeps the
# spike from being OOM-killed; it only bites when the heap really is too big.
export GOGC="${GOGC:-100}"
export GOMEMLIMIT="${GOMEMLIMIT:-12GiB}"

# A few of the fetched projects need one-line source fixes that cannot be
# expressed from this tree (see the header of the script). They are applied
# here, after the sync and before anything is compiled, and --strict stops the
# build if a patch no longer matches its anchor instead of letting the
# compiler fail 30 minutes later with a message that does not say why.
echo "==> patching the fetched OrangeFox sources"
python3 "$TREE/tools/patch_orangefox_sources.py" --root . --strict

# adbd is what lets the recovery be driven over USB once it boots.
# The image header version in BOARD_BOOT_HEADER_VERSION is Android 13+ (v4);
# AOSP 12.1's mkbootimg may refuse to wrap a v4 vendor_boot. That is not fatal
# here: the flashing image is repacked from the stock template, and all this
# step has to produce is the recovery ramdisk tree in $OUT/recovery/root. So
# tolerate a failing image target as long as the ramdisk was built.
set +e
mka adbd recoveryimage vendorbootimage -j"${JOBS}"
mka_rc=$?
set -e
echo "==> mka returned $mka_rc"
# A ramdisk directory proves nothing: ninja creates $OUT/recovery/root on its
# first recovery rule and leaves a partial tree behind when a later compile
# fails. Packing that produced images that were missing libs (the verifier
# then blamed the trimmer, not the compiler). Only a successful mka is
# followed by packing; a failed one stops here with its own error.
if [ "$mka_rc" -ne 0 ]; then
	echo "E: mka failed (rc=$mka_rc); not packing an incomplete ramdisk." >&2
	exit 1
fi

echo "==> locating the built recovery ramdisk"
RAMDISK="$OUT/recovery/root"
if [ ! -d "$RAMDISK" ]; then
	echo "    recovery/root is missing, using the RECOVERY fragment of the built image"
	python3 "$TOOL" extract "$OUT/vendor_boot.img" -o "$OUT/built" --raw
	RAMDISK="$(ls "$OUT"/built/1_recovery_* | head -n 1)"
fi
echo "    $RAMDISK ($(du -sh "$RAMDISK" | cut -f1))"
test -e "$RAMDISK/system/bin/recovery" || test -e "$RAMDISK"

# vendor_boot is a fixed 64 MiB partition that the bootloader loads whole, and
# the stock image uses 25 MB of it. A stock OrangeFox ramdisk is ~99 MiB of
# cpio; the tree is trimmed down to what the UI actually runs before it is
# packed, and the result has to stay close to the stock content size.
if [ -d "$RAMDISK" ]; then
	echo "==> trimming the recovery ramdisk"
	python3 "$TREE/tools/trim_recovery_ramdisk.py" --root "$RAMDISK"
fi

# The bootloader concatenates the fragments on every boot, so the recovery
# ramdisk also takes part in a normal Android boot.  The stock RECOVERY
# fragment carries first_stage_ramdisk/fstab.mt8786 (ro.hardware is mt8786,
# while the PLATFORM fragment only ships fstab.mt6768); without it first-stage
# init panics with "Failed to create FirstStageMount : failed to read default
# fstab for first stage mount" and the tablet hangs on the Lenovo logo.
echo "==> seeding the stock first-stage fstab"
python3 "$TREE/tools/vendor_boot_tool.py" seed-fstab \
	--stock "$TREE/prebuilt/vendor_boot_stock.img" \
	--root "$RAMDISK"

echo "==> repacking into the stock vendor_boot"
# --keep-platform is not optional: the stock PLATFORM (type 1) fragment is
# first-stage init's vendor ramdisk, with the kernel modules and the MTK init
# scripts, so it has to stay byte for byte.  Only the RECOVERY fragment is
# replaced.
python3 "$TOOL" repack \
	--stock "$TREE/prebuilt/vendor_boot_stock.img" \
	--recovery-ramdisk "$RAMDISK" \
	--keep-platform \
	--compress lz4 \
	--out "$OUT/vendor_boot_orangefox.img"

echo "==> verifying the result"
python3 "$TREE/tools/verify_vendor_boot.py" \
	--image "$OUT/vendor_boot_orangefox.img" \
	--stock "$TREE/prebuilt/vendor_boot_stock.img"

sha256sum "$OUT/vendor_boot_orangefox.img" | tee "$OUT/vendor_boot_orangefox.img.sha256"
echo
echo "DONE: $OUT/vendor_boot_orangefox.img"
