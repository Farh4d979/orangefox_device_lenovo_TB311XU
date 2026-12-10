#!/usr/bin/env python3
#
# Copyright (C) 2026 The OrangeFox Recovery Project
#
# SPDX-License-Identifier: GPL-3.0-only
#
# trim_recovery_ramdisk.py - drop the parts of a built recovery/root tree that
# this device's bootloader cannot afford.
#
# vendor_boot is a fixed 64 MiB partition and the stock image already uses 25 MB
# of it (12.0 MiB PLATFORM + 16.8 MiB RECOVERY).  MediaTek's LK loads the whole
# vendor_boot into SRAM while booting, so a direct OrangeFox build (~99 MiB of
# cpio, ~60 MiB of image) is not bootable even when it fits the partition.
#
# Everything below is either only reachable through packages (which the ramdisk
# has no APEX/app support for), a second implementation of a tool busybox
# already ships, or an A/B OTA component that a single ramdisk never runs.
#
# usage: trim_recovery_ramdisk.py --root RECOVERY_ROOT [--report]
#
import argparse
import os
import shutil
import sys

# Whole directories.
DROP_DIRS = [
    # no APEX support in this ramdisk (TW_EXCLUDE_APEX)
    'system/apex',
    'system/app',
    'system/priv-app',
    'system/firmware',
    'vendor/app',
    'vendor/overlay',
    'vendor/firmware',
    'vendor/firmware_mnt',
    'vendor/dsp',
    'vendor/lib/rfsa',
    'system/lib/rfsa',
]

# Individual files.
DROP_FILES = [
    # A/B OTA: no update_engine in a recovery boot
    'system/bin/update_engine_sideload',
    'system/bin/snapuserd',
    'system/bin/keystore2',
    # only used by the sideload stack above
    'system/lib64/libicui18n.so',
    'system/lib64/libicuuc.so',
    'system/lib64/libprotobuf-cpp-full.so',
    # Do NOT drop libchrome.so: libtar.so lists it in DT_NEEDED, and
    # /system/bin/recovery links libtar, so dropping it makes the binary die
    # with 'CANNOT LINK EXECUTABLE "/system/bin/recovery": library
    # "libchrome.so" not found' and the recovery restarts in a loop behind the
    # splash logo forever (seen on the 2026-12-10 build).
    'system/lib64/libclang_rt.ubsan_standalone-aarch64-android.so',
    # third party payloads
    'sbin/ksud',
    'sbin/aapt',
    'sbin/bash',
    # 5 MB of CJK glyphs; the default font covers Latin/Cyrillic
    'twres/fonts/wqy-microhei.ttf',
]


def human(n):
    return '%.1f MiB' % (n / (1 << 20))


def path_size(path):
    if os.path.islink(path) or os.path.isfile(path):
        try:
            return os.lstat(path).st_size
        except OSError:
            return 0
    total = 0
    for base, dirs, files in os.walk(path):
        for f in files:
            q = os.path.join(base, f)
            if not os.path.islink(q):
                try:
                    total += os.lstat(q).st_size
                except OSError:
                    pass
    return total


def drop(path):
    try:
        if os.path.isdir(path) and not os.path.islink(path):
            shutil.rmtree(path)
        else:
            os.unlink(path)
    except OSError as e:
        print('  ! cannot drop %s: %s' % (path, e), file=sys.stderr)
        return False
    return True


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--root', required=True)
    ap.add_argument('--report', action='store_true')
    args = ap.parse_args()

    root = args.root
    if not os.path.isdir(root):
        raise SystemExit('E: %s is not a directory' % root)

    if args.report:
        rows = sorted(((path_size(os.path.join(root, d)), d) for d in os.listdir(root)),
                      reverse=True)
        for size, name in rows:
            print('%10s  %s' % (human(size), name))
        return 0

    before = path_size(root)
    dropped = 0
    for rel in DROP_DIRS + DROP_FILES:
        path = os.path.join(root, *rel.split('/'))
        if not os.path.lexists(path):
            continue
        size = path_size(path)
        if drop(path):
            dropped += 1
            print('  dropped %-52s %10s' % (rel, human(size)))

    print('recovery ramdisk: %s -> %s (%d paths dropped)'
          % (human(before), path_size(root), dropped))
    return 0


if __name__ == '__main__':
    sys.exit(main())