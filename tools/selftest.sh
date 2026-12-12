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

echo "==> checking the source-tree patch"
# The OrangeFox sources arrive through orangefox_sync.sh, not through this
# repository, so the one compile fix that lives inside another project is
# applied by tools/patch_orangefox_sources.py before mka. Run it against
# fixtures: a partitionmanager.cpp shaped like fox_12.1's include block with the
# two AID_MEDIA_RW calls that failed run 49034054662, plus the already-patched,
# unused-constant, missing-anchor, fallback-anchor, CRLF and missing-file cases.
python3 "$HERE/patch_orangefox_sources.py" --selftest "$WORK/patch"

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


echo "==> checking the init scripts that ship in the ramdisk"
# The stock ramdisk still carries bootable/recovery's init.rc (it owns the
# configfs gadget) and TWRP's legacy android_usb init.recovery.usb.rc, so this
# part runs on our files directly: init.recovery.usb.rc must place the gadget
# on the Lenovo ids and bind it from the ffs.ready trigger, and prebuilt/init.rc
# must import it, never mkdir a gadget path itself, never touch the legacy
# interface, and mount functionfs without no_disconnect (adbd re-mounts).
USB_RC="$DEVICE_DIR/recovery/root/init.recovery.usb.rc"
INIT_RC="$DEVICE_DIR/prebuilt/init.rc"
fail=0
require() {
    if ! grep -qF -- "$2" "$1"; then
        echo "E: $(basename "$1") lacks: $2" >&2
        fail=1
    fi
}
forbid() {
    if grep -qF -- "$2" "$1"; then
        echo "E: $(basename "$1") still contains: $2" >&2
        fail=1
    fi
}
require "$USB_RC" 'on property:sys.usb.ffs.ready=1 && property:sys.usb.config=adb'
require "$USB_RC" 'write /config/usb_gadget/g1/idVendor 0x17EF'
require "$USB_RC" 'write /config/usb_gadget/g1/idProduct 0x7EF1'
require "$USB_RC" 'write /config/usb_gadget/g1/UDC ${sys.usb.controller}'
require "$USB_RC" 'on property:sys.usb.config=mtp,adb'
forbid "$USB_RC" '/sys/class/android_usb'
require "$INIT_RC" 'import /init.recovery.usb.rc'
require "$INIT_RC" 'import /init.recovery.${ro.hardware}.rc'
require "$INIT_RC" 'mount functionfs adb /dev/usb-ffs/adb uid=2000,gid=2000'
forbid "$INIT_RC" 'no_disconnect=1'
if [ "$(grep -c 'mkdir /config/usb_gadget' "$INIT_RC")" -ne 0 ]; then
    echo "E: prebuilt/init.rc creates a gadget path; init.recovery.usb.rc owns them" >&2
    fail=1
fi
if [ "$(head -n 1 "$INIT_RC")" != 'import /init.recovery.usb.rc' ]; then
    echo "E: prebuilt/init.rc must start with the init.recovery.usb.rc import" >&2
    fail=1
fi
if [ "$fail" -ne 0 ]; then
    exit 1
fi
echo "    init scripts ok"
echo
echo "SELF TEST PASSED"