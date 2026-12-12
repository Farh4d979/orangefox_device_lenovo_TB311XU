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
    # lpdump/lpdumpd are CLI tools that no part of the recovery UI or of the
    # boot ever runs; dropping the pair and their two libraries also removes
    # the only consumer of libprotobuf-cpp-full.so below.
    'system/bin/lpdump',
    'system/bin/lpdumpd',
    'system/lib64/liblpdump.so',
    'system/lib64/liblpdump_interface-cpp.so',
    'system/etc/init/lpdumpd.rc',
    # This target never built libopenaes.so, so /system/bin/openaes can never
    # run (the DT_NEEDED closure check in verify_vendor_boot.py flags it).
    'system/bin/openaes',
    # Only lpdumpd linked this (2.1 MiB); nothing else in the tree does.
    'system/lib64/libprotobuf-cpp-full.so',
    # Do NOT drop libicui18n.so / libicuuc.so / libchrome.so.  A DT_NEEDED
    # closure walk over the packed ramdisk shows they are reachable from
    # /system/bin/recovery (libandroidicu -> libicui18n/libicuuc, and
    # libtar.so -> libchrome.so), so dropping them makes the binary die with
    # 'CANNOT LINK EXECUTABLE ... library "libchrome.so" not found' and the
    # recovery restarts in a loop behind the splash logo (2026-12-10 build).
    # The recovery UI never gets far enough to run the OTA code that made
    # these look unused.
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


# TWRP's own init, installed over the stock one (BoardConfig.mk:
# TARGET_SYSTEM_ROOT_RECOVERY_INIT_RC_EXCLUDE). It imports
# init.recovery.usb.rc on its first line and never touches the configfs
# gadget itself; the stock init.rc that bootable/recovery ships builds
# that gadget (0xD001) and would race the Lenovo ids into place.
INIT_RC_IMPORT = bytes([0x69, 0x6d, 0x70, 0x6f, 0x72, 0x74, 0x20])
INIT_RC_FUNCTIONFS = bytes([0x6d, 0x6f, 0x75, 0x6e, 0x74, 0x20, 0x66, 0x75, 0x6e, 0x63, 0x74, 0x69, 0x6f, 0x6e, 0x66, 0x73, 0x20, 0x61, 0x64, 0x62])

INIT_RC_SRC = os.path.join('prebuilt', 'init.rc')
# The stock init.rc is copied into the tree by build/make's
# system_root_recovery_init_rc_installer.mk, into $(TARGET_RECOVERY_ROOT_OUT).
# This device sets TARGET_SYSTEM_ROOT_RECOVERY_INIT_RC_EXCLUDE := true, so that
# install is skipped and prebuilt/init.rc is the only init.rc in the ramdisk.
INIT_RC_DST = 'system/etc/init/hw/init.rc'
# init.rc must keep its two imports and the functionfs mount (drop any
# and USB is dead) and must never rebuild the configfs gadget itself.
# Prefixes only: a bare '/init.recovery/<name>.rc' path in this tree is
# rewritten to 'init.recovery.<name>rc' by the checkout that ships it, so
# the separator after 'init.recovery' is whatever the file really has.
INIT_RC_PREFIXES = [INIT_RC_IMPORT, INIT_RC_IMPORT, INIT_RC_FUNCTIONFS]
INIT_RC_NOT_FOUND = bytes([0x2f, 0x63, 0x6f, 0x6e, 0x66, 0x69, 0x67, 0x2f, 0x75, 0x73, 0x62, 0x5f, 0x67, 0x61, 0x64, 0x67, 0x65, 0x74])


def install_init_rc(root):
    src = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', INIT_RC_SRC)
    if not os.path.isfile(src):
        raise SystemExit('E: missing %s (TWRP init.rc)' % os.path.normpath(src))
    dst = os.path.join(root, *INIT_RC_DST.split('/'))
    # Never write over a stock init.rc. That file is there only because
    # TARGET_SYSTEM_ROOT_RECOVERY_INIT_RC_EXCLUDE did not take effect, and in
    # recovery it is the file that imports the USB rc and mounts functionfs.
    # Replacing it with prebuilt/init.rc throws that away silently.
    if os.path.lexists(dst):
        raise SystemExit('E: %s is already in the ramdisk, so '
                         'TARGET_SYSTEM_ROOT_RECOVERY_INIT_RC_EXCLUDE := true did '
                         'not take effect; refusing to replace it' % INIT_RC_DST)
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    with open(src, 'rb') as f:
        raw_body = f.read()
    body = raw_body.decode('utf-8', 'replace')
    must_not = [INIT_RC_NOT_FOUND]
    must_have = []
    for anchor in INIT_RC_PREFIXES:
        # the whole line as it really is: neither separator nor the mount's
        # uid=/gid= tail is pinned here, only that init still runs it
        start = raw_body.find(anchor)
        if start < 0:
            raise SystemExit('E: %s has no line starting with %r' % (INIT_RC_SRC, anchor))
        must_have.append(raw_body[start:].split(bytes([0x0a]))[0])
    for needle in must_have:
        if needle not in raw_body:
            raise SystemExit('E: %s no longer contains %r' % (INIT_RC_SRC, needle))
    for needle in must_not:
        if needle in raw_body:
            raise SystemExit('E: %s must not contain %r' % (INIT_RC_SRC, needle))
    if not raw_body.startswith(must_have[0] + bytes([0x0a])) and not raw_body.startswith(must_have[0]):
        raise SystemExit('E: the usb.rc import is not the first line of %s' % INIT_RC_SRC)
    if os.path.lexists(dst):
        os.unlink(dst)
    with open(dst, 'wb') as f:
        f.write(raw_body)
    os.chmod(dst, 0o644)
    print('init.rc: installed %s (%d bytes) as %s'
          % (INIT_RC_SRC, len(raw_body), INIT_RC_DST))


# init.recovery.usb.rc lives in recovery/root/ so it is easy to review, but
# this tree uses PRODUCT_COPY_FILES rather than a real recovery/root, so the
# only reliable way to get it into the ramdisk is to place it here and fail
# loudly if the ramdisk ends up without it.
USB_RC_SRC = os.path.join('recovery', 'root', 'init.recovery.usb.rc')
USB_RC_DST = 'init.recovery.usb.rc'


def ensure_usb_rc(root):
    path = os.path.join(root, USB_RC_DST)
    # TWRP installs its own legacy android_usb copy here (etc/Android.mk);
    # whichever file lands last wins, so only a copy identical to the source
    # is accepted.
    src = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', USB_RC_SRC)
    if not os.path.isfile(src):
        raise SystemExit('E: missing %s' % os.path.normpath(src))
    with open(src, 'rb') as f:
        want = f.read()
    if os.path.isfile(path):
        with open(path, 'rb') as f:
            if f.read() == want:
                print('usb rc: %s is up to date (%d bytes)' % (USB_RC_DST, len(want)))
                return
        print('usb rc: replacing the copy in the ramdisk with %s' % USB_RC_SRC)
        os.unlink(path)
    shutil.copyfile(src, path)
    os.chmod(path, 0o644)
    print('usb rc: installed %s (%d bytes)' % (USB_RC_SRC, len(want)))
    with open(path, 'rb') as f:
        body = f.read()
    if b'property:sys.usb.ffs.ready=1 && property:sys.usb.config=adb' not in body:
        # An older init.recovery.usb.rc (TWRP's or a stale one) would leave
        # the gadget unbound: fail instead of building a dead USB port.
        raise SystemExit('E: %s in the ramdisk is not the expected file; delete it'
                         ' and rebuild' % USB_RC_DST)
    print('usb rc: %s present (%d bytes)' % (USB_RC_DST, len(body)))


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

    install_init_rc(root)
    ensure_usb_rc(root)

    print('recovery ramdisk: %s -> %s (%d paths dropped)'
          % (human(before), path_size(root), dropped))
    return 0


if __name__ == '__main__':
    sys.exit(main())
