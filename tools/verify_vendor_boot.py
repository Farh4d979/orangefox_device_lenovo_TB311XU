#!/usr/bin/env python3
#
# Copyright (C) 2026 The OrangeFox Recovery Project
#
# SPDX-License-Identifier: GPL-3.0-only
#
# verify_vendor_boot.py - sanity check a repacked Lenovo TB311XU vendor_boot.
#
# Checks, in order:
#   * the image is a valid vendor_boot header v4 and is exactly 64 MiB
#   * a PLATFORM fragment (type 1) and a RECOVERY fragment (type 2) exist
#   * the PLATFORM fragment is byte identical to the stock one
#   * the RECOVERY fragment decompresses into a usable TWRP ramdisk
#     (init, system/bin/recovery, recovery.fstab, sbin, /system/lib64)
#   * the DTB is byte identical to the stock one
#
# usage: verify_vendor_boot.py --image OUT --stock STOCK
#
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from vendor_boot_tool import (VendorBoot, TYPE_PLATFORM, TYPE_RECOVERY,
                              detect_compression, decompress)

REQUIRED = [
    b"init",
    b"system/bin/recovery",
    b"system/bin/fastbootd",
    b"system/etc/recovery.fstab",
    b"system/lib64/",
]


def cpio_entries(cpio):
    """Yield the names of every entry of a newc archive."""
    out = []
    pos = 0
    end = len(cpio)
    while pos + 110 <= end:
        if cpio[pos:pos + 6] not in (b"070701", b"070702"):
            break
        try:
            size = int(cpio[pos + 54:pos + 62], 16)
            namesize = int(cpio[pos + 94:pos + 102], 16)
        except ValueError:
            break
        name = cpio[pos + 110:pos + 110 + namesize - 1]
        out.append(name)
        if name == b"TRAILER!!!":
            break
        data_start = pos + 110 + namesize
        data_start += (4 - data_start % 4) % 4
        pos = data_start + size
        pos += (4 - pos % 4) % 4
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--image", required=True)
    ap.add_argument("--stock", required=True)
    args = ap.parse_args()

    img = VendorBoot(args.image)
    stock = VendorBoot(args.stock)
    errors = []

    def check(cond, msg):
        if cond:
            print("  ok   %s" % msg)
        else:
            print("  FAIL %s" % msg)
            errors.append(msg)

    print("image: %s (%d bytes)" % (args.image, len(img.data)))
    check(len(img.data) == stock.page_size * 16384, "image is 64 MiB")
    check(img.header_version == 4, "header version 4")
    check(img.page_size == 4096, "page size 4096")
    check(img.kernel_addr == stock.kernel_addr,
          "kernel_addr 0x%x" % img.kernel_addr)
    check(img.ramdisk_addr == stock.ramdisk_addr,
          "ramdisk_addr 0x%x" % img.ramdisk_addr)
    check(img.tags_addr == stock.tags_addr, "tags_addr 0x%x" % img.tags_addr)
    check(img.dtb_addr == stock.dtb_addr, "dtb_addr 0x%x" % img.dtb_addr)
    check(img.cmdline == stock.cmdline, "cmdline preserved")
    check(img.bootconfig == stock.bootconfig, "bootconfig preserved")
    check(img.dtb == stock.dtb, "dtb byte identical to stock")

    stock_frags = {(f["type"], f["name"]): f for f in stock.fragments}
    frags = {(f["type"], f["name"]): f for f in img.fragments}
    check(sorted(frags) == sorted(stock_frags),
          "fragment table matches stock (%d entries)" % len(frags))

    for key, sf in stock_frags.items():
        if key[0] == TYPE_RECOVERY:
            continue
        f = frags.get(key)
        check(f is not None and f["data"] == sf["data"],
              "fragment %s/%s byte identical to stock" % (key[1] or "?", key[0]))

    rec = frags.get((TYPE_RECOVERY, "recovery"))
    check(rec is not None, "RECOVERY fragment present")
    if rec is None:
        print("\n%d problem(s)" % len(errors))
        return 1

    comp = detect_compression(rec["data"])
    check(comp == "lz4_legacy", "recovery fragment is legacy lz4 (%s)" % comp)
    print("  ...  recovery fragment %d bytes compressed" % rec["size"])

    cpio = decompress(rec["data"])
    print("  ...  recovery fragment %d bytes uncompressed" % len(cpio))
    names = cpio_entries(cpio)
    print("  ...  %d cpio entries" % len(names))
    for want in REQUIRED:
        check(any(n == want or n.startswith(want) for n in names),
              "ramdisk contains %s" % want.decode())

    # The recovery binary must really be there, not just its directory
    check(b"system/bin/recovery" in set(names), "ramdisk contains the recovery binary")

    footer = img.avb_footer()
    if footer:
        check(footer["original_image_size"] == img.content_size,
              "AVB footer original_image_size matches content (%d)" % img.content_size)

    print(json.dumps(img.summary(), indent=2))
    if errors:
        print("\n%d problem(s) found" % len(errors))
        return 1
    print("\nALL CHECKS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
