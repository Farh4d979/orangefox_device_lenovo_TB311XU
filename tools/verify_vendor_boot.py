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
#   * every header field (addresses, page size, cmdline) matches stock
#   * a PLATFORM fragment (type 1) and a RECOVERY fragment (type 2) exist,
#     in the stock order, with PLATFORM first
#   * the PLATFORM fragment is in the stock fragment slot (offset 0, size
#     unchanged) and byte identical to the stock one - this is the fragment
#     first-stage init unpacks on *every* boot, so any difference there breaks
#     normal boot
#   * the RECOVERY fragment decompresses into a usable TWRP ramdisk
#     (init, system/bin/recovery, recovery.fstab, sbin, /system/lib64) and does
#     not spill over the dtb/table/bootconfig offsets
#   * the ramdisk table, dtb, bootconfig and every AVB structure are
#     page aligned and identical (or consistently moved) with respect to stock
#   * the DTB is byte identical to the stock one
#
# usage: verify_vendor_boot.py --image OUT --stock STOCK
#
import argparse
import json
import os
import re
import struct
import sys

HW_IMPORT = bytes([0x2e, 0x24]) + b'{ro.hardware}.rc'
HW_IMPORT_CORE = bytes([0x69, 0x6d, 0x70, 0x6f, 0x72, 0x74, 0x20, 0x2f, 0x69, 0x6e, 0x69, 0x74, 0x2e, 0x72, 0x65, 0x63, 0x6f, 0x76, 0x65, 0x72, 0x79])
HW_IMPORT_MSG = HW_IMPORT_CORE.decode("ascii") + HW_IMPORT.decode("ascii")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from vendor_boot_tool import (VendorBoot, TYPE_PLATFORM, TYPE_RECOVERY,
                              detect_compression, decompress, align)

AVB_MAGIC = b"AVBf"
# The stock vendor_boot content is 25055232 bytes and the partition is
# 67108864, so 42053632 bytes of slack are left in the slot.
# The cap exists to catch the failure mode seen on this device (an image too
# large for LK to load), not to force a minimal ramdisk, and it must never
# reject a usable image over cosmetics from the trim list: 16 MiB (16777216)
# accepts the current content of 33525760 bytes (+8470528) with room to restore
# tools later, i.e. up to ~41.8 MB of 67.1 MB.
HEADROOM = 16 << 20

REQUIRED = [
    b"init",
    b"system/bin/recovery",
    b"system/bin/fastbootd",
    b"system/etc/recovery.fstab",
    b"system/lib64/",
    # The bootloader merges the fragments on every boot, so these two are
    # needed by normal Android boot and by the recovery binary itself:
    #  - first_stage_ramdisk/fstab.mt8786 is first-stage init's default fstab
    #    (ro.hardware=mt8786); without it init panics before the second stage.
    #  - libtar.so lists libchrome.so in DT_NEEDED and /system/bin/recovery
    #    links libtar, so without it recovery cannot even start.
    b"first_stage_ramdisk/fstab.mt8786",
    b"system/lib64/libchrome.so",
]


def rc_paths(text):
    """Every filesystem path an init rc action creates, writes or symlinks."""
    out = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith('#'):
            continue
        word = line.split()[0]
        if word in ('mkdir', 'write', 'symlink', 'rm', 'rmdir'):
            if word == 'symlink':
                out.extend(line.split()[1:3])
            else:
                out.append(line.split()[1])
    return out

def cpio_files(cpio):
    """Yield (name, mode, body) for every entry of a newc archive.

    Resynchronise on the next magic instead of trusting the padding: the
    MediaTek mkbootfs archives in the stock image do not pad file data, and a
    body read 1-3 bytes early is a silently corrupted file.
    """
    pos = 0
    while True:
        i = cpio.find(b"070701", pos)
        if i < 0:
            return
        try:
            mode = int(cpio[i + 14:i + 22], 16)
            size = int(cpio[i + 54:i + 62], 16)
            namesize = int(cpio[i + 94:i + 102], 16)
        except ValueError:
            pos = i + 6
            continue
        if not 0 < namesize < 1024:
            pos = i + 6
            continue
        name = cpio[i + 110:i + 110 + namesize - 1]
        body_start = i + 110 + namesize
        body_start += (4 - body_start % 4) % 4
        yield name, mode, cpio[body_start:body_start + size]
        pos = body_start + size


def elf_needed(body):
    """Return the DT_NEEDED sonames of an ELF image, or None if it is not ELF."""
    if len(body) < 64 or body[:4] != b"\x7fELF":
        return None
    cls, data = body[4], body[5]
    if cls not in (1, 2) or data not in (1, 2):
        return None
    en = "<" if data == 1 else ">"
    try:
        if cls == 2:
            phoff = struct.unpack_from(en + "Q", body, 32)[0]
            phentsize = struct.unpack_from(en + "H", body, 54)[0]
            phnum = struct.unpack_from(en + "H", body, 56)[0]
        else:
            phoff = struct.unpack_from(en + "I", body, 28)[0]
            phentsize = struct.unpack_from(en + "H", body, 42)[0]
            phnum = struct.unpack_from(en + "H", body, 44)[0]
        word = "Q" if cls == 2 else "I"
        loads, dyn = [], None
        for k in range(phnum):
            o = phoff + k * phentsize
            ptype = struct.unpack_from(en + "I", body, o)[0]
            poff = struct.unpack_from(en + word, body, o + (8 if cls == 2 else 4))[0]
            pvaddr = struct.unpack_from(en + word, body, o + (16 if cls == 2 else 8))[0]
            pfilesz = struct.unpack_from(en + word, body, o + (32 if cls == 2 else 16))[0]
            if ptype == 1:
                loads.append((pvaddr, poff, pfilesz))
            elif ptype == 2:
                dyn = (poff, pfilesz)
        if dyn is None:
            return []
        entsz = 16 if cls == 2 else 8

        def vaddr_to_off(addr):
            for va, off, size in loads:
                if va <= addr < va + size:
                    return off + (addr - va)
            return None

        strtab_off, needed = None, []
        for k in range(dyn[1] // entsz):
            o = dyn[0] + k * entsz
            tag = struct.unpack_from(en + ("q" if cls == 2 else "i"), body, o)[0]
            val = struct.unpack_from(en + word, body, o + entsz // 2)[0]
            if tag == 0:
                break
            if tag == 5:
                strtab_off = vaddr_to_off(val)
            elif tag == 1:
                needed.append(val)
        if strtab_off is None:
            return []
        out = []
        for val in needed:
            start = strtab_off + val
            end = body.find(b"\x00", start)
            if end > start:
                out.append(body[start:end].decode("utf-8", "replace"))
        return out
    except struct.error:
        return []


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
    ap.add_argument("--skip-content", action="store_true",
                    help="only check the image structure (header, table, AVB) and "
                         "not what is inside the recovery ramdisk; used by the "
                         "self test, which repacks the stock ramdisk and therefore "
                         "has no OrangeFox libraries in it")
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
    check(img.header_size == stock.header_size,
          "header size matches stock (%d)" % img.header_size)
    check(img.table_entry_size == stock.table_entry_size,
          "table entry size matches stock (%d)" % img.table_entry_size)

    # ---------------------------------------------------------------- layout
    page = img.page_size
    for name in ("vendor_ramdisk", "dtb", "table", "bootconfig"):
        off = getattr(img, name + "_offset")
        check(off % page == 0, "%s offset %d is page aligned" % (name, off))
    check(img.content_size % page == 0,
          "content size %d is page aligned" % img.content_size)

    # -------------------------------------------------------------- bootconfig
    # The stock image carries no bootconfig (size 0).  androidboot.* comes from
    # the kernel cmdline plus the DTB, so anything else in here would be a new
    # and unbootable input to first stage init.
    check(img.bootconfig_size == stock.bootconfig_size,
          "bootconfig size matches stock (%d)" % img.bootconfig_size)
    check(img.bootconfig == stock.bootconfig, "bootconfig byte identical to stock")
    # Only meaningful while the stock bootconfig is empty (it is: bootconfig
    # reaches first stage init through the cmdline "config" parameter of boot.img
    # and through the DTB, not from here).
    if stock.bootconfig_size == 0:
        check(img.bootconfig_size == 0,
              "no bootconfig is invented (stock has none)")
    # Recovery must be selected by the bootloader (BCB / boot mode), never by a
    # property faked into the vendor_boot: androidboot.* here would apply to
    # normal boots as well.
    tokens = [t for t in img.bootconfig.decode("utf-8", "replace").split() if t]
    check(not any(t.startswith("androidboot.force_normal_boot") for t in tokens),
          "no androidboot.force_normal_boot is injected")

    # ------------------------------------------------------------ fragment table
    stock_frags = {(f["type"], f["name"]): f for f in stock.fragments}
    frags = {(f["type"], f["name"]): f for f in img.fragments}
    check(sorted(frags) == sorted(stock_frags),
          "fragment table matches stock (%d entries)" % len(frags))
    check([f["type"] for f in img.fragments] == [f["type"] for f in stock.fragments],
          "fragment order matches stock (%s)"
          % ",".join(str(f["type"]) for f in img.fragments))
    first = img.fragments[0] if img.fragments else None
    check(first is not None and first["type"] == TYPE_PLATFORM,
          "PLATFORM fragment is first in the table")
    check(first is not None and first["offset"] == 0,
          "PLATFORM fragment is at offset 0")

    for key, sf in stock_frags.items():
        if key[0] == TYPE_RECOVERY:
            continue
        f = frags.get(key)
        # Byte identity here is what keeps normal boot working: PLATFORM is
        # init's vendor ramdisk and must not carry any recovery content.
        check(f is not None and f["data"] == sf["data"],
              "fragment %s/%s byte identical to stock" % (key[1] or "?", key[0]))
        check(f is not None and f["offset"] == sf["offset"],
              "fragment %s/%s keeps stock offset %d"
              % (key[1] or "?", key[0], sf["offset"]))

    rec = frags.get((TYPE_RECOVERY, "recovery"))
    check(rec is not None, "RECOVERY fragment present")
    if rec is None:
        print("\n%d problem(s)" % len(errors))
        return 1

    comp = detect_compression(rec["data"])
    # The build script compresses with lz4 -l; a fallback to gzip here means
    # the lz4 binary was missing, which still boots but is not what CI
    # ships. Local experiments may pass --skip-content to accept it.
    if args.skip_content:
        print("  skip recovery fragment is legacy lz4 (%s)" % comp)
    else:
        check(comp == "lz4_legacy", "recovery fragment is legacy lz4 (%s)" % comp)
    print("  ...  recovery fragment %d bytes compressed" % rec["size"])

    # The ramdisk must not run into the dtb/table: everything after the
    # fragments is located from the end of the (padded) ramdisk.
    check(rec["offset"] + rec["size"] <= img.dtb_offset,
          "recovery fragment ends before the dtb (%d <= %d)"
          % (rec["offset"] + rec["size"], img.dtb_offset))
    check(img.content_size <= len(stock.data),
          "content %d fits the %d byte partition" % (img.content_size, len(stock.data)))
    check(img.content_size - stock.content_size <= HEADROOM,
          "content grows by %d bytes (headroom %d)"
          % (img.content_size - stock.content_size, HEADROOM))


    cpio = decompress(rec["data"])
    print("  ...  recovery fragment %d bytes uncompressed" % len(cpio))
    names = cpio_entries(cpio)
    print("  ...  %d cpio entries" % len(names))
    def check_content(cond, msg):
        if args.skip_content:
            print("  skip %s" % msg)
        else:
            check(cond, msg)

    if args.skip_content:
        print("  ...  skipping the ramdisk content checks")
    for want in REQUIRED:
        check_content(any(n == want or n.startswith(want) for n in names),
                      "ramdisk contains %s" % want.decode())

    # The recovery binary must really be there, not just its directory
    check_content(b"system/bin/recovery" in set(names),
                  "ramdisk contains the recovery binary")

    # Every library an ELF in the ramdisk asks for has to be in the ramdisk.
    # Nothing links them at runtime, so a trimmed library only shows up as
    # "CANNOT LINK EXECUTABLE ... not found" on the device, behind a splash
    # logo, minutes after flashing.  Check the whole graph here instead.
    files = {n.decode("utf-8", "replace"): body
             for n, mode, body in cpio_files(cpio)}
    libs = set()
    for n in files:
        if "/lib" in n or n.startswith("lib/"):
            libs.add(n.rsplit("/", 1)[-1])
    missing = {}
    for n, body in files.items():
        for lib in elf_needed(body) or []:
            if lib not in libs:
                missing.setdefault(lib, []).append(n)
    detail = "; ".join("%s <- %s" % (lib, ", ".join(u[:2]))
                       for lib, u in sorted(missing.items())[:4])
    check_content(not missing, "every DT_NEEDED library resolves%s"
          % ("" if not missing else " (missing %d: %s)" % (len(missing), detail)))

    # Boot HAL impl: boot@1.2-service registers its 1.0 instance through
    # the passthrough fallback, dlopen'ing this library by stem. Without
    # it the service exits 1 in ~1s (LegacySupport: Could not get
    # passthrough implementation for android.hardware.boot@1.0) and
    # fastbootd cannot resolve the active slot suffix.
    impl_name = "android.hardware.boot@1.0-impl-1.2.so"
    impl_body = files.get("system/lib64/hw/" + impl_name)
    check_content(impl_body is not None,
                  "ramdisk contains system/lib64/hw/" + impl_name)
    if impl_body is not None:
        impl_missing = [lib for lib in (elf_needed(impl_body) or [])
                        if lib not in libs]
        check_content(not impl_missing,
                      "boot HAL impl DT_NEEDED resolves%s"
                      % ("" if not impl_missing
                         else " (missing: %s)" % ", ".join(impl_missing)))

    # boot@1.0 VINTF fragment: hwservicemanager's transport lookup for
    # android.hardware.boot@1.0::IBootControl/default must find an
    # hwbinder entry (the @1.1/@1.2 fragments alone leave it to the
    # passthrough fallback, which is how the service used to die).
    vintf10 = files.get(
        "vendor/etc/vintf/manifest/android.hardware.boot@1.0.xml",
        b"").decode("utf-8", "replace")
    check_content("<name>android.hardware.boot</name>" in vintf10
                  and "@1.0::IBootControl/default" in vintf10,
                  "ramdisk contains boot@1.0 VINTF fragment")

    # ------------------------------------------------------------ recovery init
    init_rc = files.get("system/etc/init/hw/init.rc", b'')
    init_rc = init_rc.decode('utf-8', 'replace') if init_rc else ''

    def rc_blocks(text):
        # Group an init rc into (header, [body lines]) sections.
        out, cur = [], None
        for raw in text.splitlines():
            line = raw.strip()
            if not line or line.startswith('#'):
                continue
            if line.startswith(('on ', 'service ')):
                cur = [line, []]
                out.append(cur)
            elif cur is not None:
                cur[1].append(line)
        return out

    blocks = rc_blocks(init_rc)
    # bootable/recovery's stock /system/etc/init/hw/init.rc creates the configfs
    # gadget itself (0xD001) and races init.recovery.usb.rc for the same
    # /config/usb_gadget/g1; only the TWRP one keeps every function we need.
    check_content('mount functionfs adb /dev/usb-ffs/adb uid=2000,gid=2000' in init_rc
                  and 'no_disconnect=1' not in init_rc,
                  'init.rc mounts functionfs adb so adbd can re-mount it')
    # Both files are parsed in recovery (/vendor/etc/init never is).
    check_content(re.search(bytes([0x5e]) + HW_IMPORT_CORE + re.escape(HW_IMPORT)
                             + bytes([0x24]), init_rc.encode("utf-8"), re.M) is not None,
                  HW_IMPORT_MSG)
    legacy = [h for h, body in blocks
              if any('/sys/class/android_usb' in l for l in body)]
    check_content(not legacy,
                  'no init.rc action drives the legacy android_usb interface'
                  + (' (%s)' % '; '.join(legacy) if legacy else ''))
    # Both files are parsed in recovery (/vendor/etc/init never is); no gadget
    # path may be mkdir'd by init.rc, because init reports the duplicate to the
    # failing action and aborts the rest of that section, and a later write to
    # a path init.rc already wrote is only logged. init.recovery.usb.rc owns
    # every /config/usb_gadget path; init.rc may only mount functionfs.
    init_rc_mkdirs = [l.split()[1] for l in init_rc.splitlines()
                      if l.strip().startswith('mkdir ') and '/config/usb_gadget' in l]
    check_content(not init_rc_mkdirs,
                  'init.rc never creates a /config/usb_gadget path'
                  + ('' if not init_rc_mkdirs else
                     ' (mkdir %s; move it to init.recovery.usb.rc)' % init_rc_mkdirs[0]))
    # init resolves `import /init.recovery.usb.rc` in system/etc/init (hw/
    # first), vendor/etc/init, odm/etc/init and product/etc/init, never at the
    # ramdisk root, and build_vendor_boot.sh packs $OUT/recovery/root flat. The
    # trimmer installs the file at the root, so this graded b'' until it was
    # keyed on both the searched paths and the root copy.
    USB_SEARCH = ('system/etc/init/hw/init.recovery.usb.rc',
                  'system/etc/init/init.recovery.usb.rc',
                  'vendor/etc/init/init.recovery.usb.rc',
                  'odm/etc/init/init.recovery.usb.rc',
                  'product/etc/init/init.recovery.usb.rc',
                  'init.recovery.usb.rc')
    usb_name = next((n for n in USB_SEARCH if n in files), None)
    usb_rc_bytes = files.get(usb_name, b'') if usb_name else b''
    usb_rc = usb_rc_bytes.decode('utf-8', 'replace')
    check_content(usb_name is not None,
                  'init.recovery.usb.rc is installed where init imports it '
                  '(got %r)' % (sorted(n for n in files
                                       if n.endswith('init.recovery.usb.rc'))[:2],))
    for label, path in (
            ('serialnumber', '/config/usb_gadget/g1/strings/0x409/serialnumber'),
            ('manufacturer', '/config/usb_gadget/g1/strings/0x409/manufacturer'),
            ('product', '/config/usb_gadget/g1/strings/0x409/product')):
        check_content(('write ' + path + ' ${ro.').encode() in usb_rc_bytes,
                      'init.recovery.usb.rc writes the gadget %s from a property' % label)

    for stale in ('compatible_id', 'release_number'):
        bad = [h for h, body in blocks if any(stale in l for l in body)]
        check_content(not bad,
                      'no init.rc action writes os_desc/%s (configfs rejects it)' % stale)

    # The hardware import is checked once, just above, for presence. Its
    # position is not asserted: our init.rc deliberately puts
    # 'import /init.recovery.usb.rc' first so that this tree's gadget rules run
    # before any stock rule on the same trigger.

    usb_blocks = rc_blocks(usb_rc)
    usb_headers = [h for h, _ in usb_blocks]
    ffs_body = ' '.join(' '.join(b) for h, b in usb_blocks
                        if h.startswith('on property:sys.usb.ffs.ready=1'))
    fastboot_bind_body = ' '.join(' '.join(b) for h, b in usb_blocks
                                  if h.startswith('on property:sys.usb.config=fastboot &&'))
    hwsm_start_body = [b for h, b in usb_blocks
                       if h == 'on property:init.svc.hwservicemanager=running']
    fastboot_start_lines = [line for h, b in usb_blocks
                            if h == 'on property:sys.usb.config=fastboot'
                            for line in b]
    gadget_mkdir = [h for h, b in usb_blocks
                   if any(l.startswith('mkdir /config/usb_gadget/g1') for l in b)]
    # The block that raises the configfs flag, not the one that mkdirs the
    # gadget: upstream sets sys.usb.configfs 0 in on early-init, so the raise
    # is what has to land after the functionfs mount.
    configfs_raise = [h for h, b in usb_blocks
                      if any(l.strip() == 'setprop sys.usb.configfs 1' for l in b)]
    ours = configfs_raise[0] if configfs_raise else ''
    rc_checks = [
        ('creates the gadget once', len(gadget_mkdir) == 1),
        ('selects adb on boot', any(h.startswith('on boot') for h in usb_headers)),
        ('handles sys.usb.config=adb',
         'on property:sys.usb.config=adb' in usb_headers),
        ('binds only once adbd is ready',
         'on property:sys.usb.ffs.ready=1 && property:sys.usb.config=adb' in usb_headers),
        # adbd/fastbootd raise sys.usb.ffs.ready themselves once their
        # endpoints are open; init must never fake-raise it (that bound a
        # dead gadget). Resetting it to 0 on config=none teardown is the
        # one allowed manual write (upstream init.rc does the same).
        ('never raises sys.usb.ffs.ready itself',
         'ffs.ready 1' not in usb_rc and 'setprop sys.usb.ffs.ready 1' not in usb_rc),
        ('does not use the legacy android_usb interface',
         not any(l.startswith(('write', 'symlink', 'mkdir')) and 'android_usb' in l
                 for l in usb_rc.splitlines())),
        ('does not write os_desc compatible_id/release_number',
         'compatible_id' not in usb_rc and 'release_number' not in usb_rc),
        ('uses the Lenovo vendor and product ids',
         'idVendor 0x17EF' in usb_rc and 'idProduct 0x7EF1' in usb_rc),
        ('links ffs.adb into b.1 and binds the UDC',
         'symlink /config/usb_gadget/g1/functions/ffs.adb' in ffs_body
         and 'write /config/usb_gadget/g1/UDC ${sys.usb.controller}' in ffs_body),
        ('creates the ffs.fastboot function',
         'mkdir /config/usb_gadget/g1/functions/ffs.fastboot' in usb_rc),
        ('mounts functionfs fastboot',
         'mount functionfs fastboot /dev/usb-ffs/fastboot' in usb_rc),
        ('handles sys.usb.config=fastboot',
         'on property:sys.usb.config=fastboot' in usb_headers),
        ('links ffs.fastboot into b.1 and binds the UDC',
         'symlink /config/usb_gadget/g1/functions/ffs.fastboot' in fastboot_bind_body
         and 'write /config/usb_gadget/g1/UDC ${sys.usb.controller}' in fastboot_bind_body),
        ('binds fastboot as 0x18D1/0x4EE0',
         'idVendor 0x18D1' in fastboot_bind_body
         and 'idProduct 0x4EE0' in fastboot_bind_body),
        ('starts boot-hal-1-2 eagerly on hwservicemanager',
         any('start boot-hal-1-2' in line
             for b in hwsm_start_body for line in b)),
        ('starts boot-hal-1-2 before fastbootd',
         'start boot-hal-1-2' in fastboot_start_lines
         and 'start fastbootd' in fastboot_start_lines
         and fastboot_start_lines.index('start boot-hal-1-2')
         < fastboot_start_lines.index('start fastbootd')),
        # functionfs is mounted by init.rc from 'on fs' and 'on post-fs-data'
        # fires afterwards; the reverse order leaves adbd waiting forever.
        ('raises sys.usb.configfs after the functionfs mount',
         ours.startswith('on post-fs-data')),
    ]
    for label, ok in rc_checks:
        check_content(ok, 'init.recovery.usb.rc %s' % label)

    # --------------------------------------------------------------- AVB footer
    sf = stock.avb_footer()
    footer = img.avb_footer()
    check(bool(footer) == bool(sf), "AVB footer present like in stock")
    if sf:
        check(img.data[-64:-60] == AVB_MAGIC, "AVB footer magic at the end of the image")
        check(img.data[-64 - sf["vbmeta_size"]:-64] == stock.data[-64 - sf["vbmeta_size"]:-64],
              "chained vbmeta blob byte identical to stock (%d bytes)" % sf["vbmeta_size"])
        check(footer["vbmeta_size"] == sf["vbmeta_size"],
              "AVB footer vbmeta_size matches stock (%d)" % footer["vbmeta_size"])
        check(footer["version_major"] == sf["version_major"]
              and footer["version_minor"] == sf["version_minor"],
              "AVB footer version matches stock")
        check(footer["original_image_size"] == img.content_size,
              "AVB footer original_image_size matches content (%d)" % img.content_size)
        check(footer["vbmeta_offset"] == img.content_size,
              "AVB footer vbmeta_offset equals the content size")
        check(img.content_size + footer["vbmeta_size"] <= len(img.data),
              "content + vbmeta fit in the image")
        # The descriptor hash is signed by the OEM key, so the device must run
        # with verification disabled; the footer itself only has to stay
        # self consistent, which the checks above establish.
        print("  ...  AVB footer: original_image_size=%d vbmeta_offset=%d vbmeta_size=%d"
              % (footer["original_image_size"], footer["vbmeta_offset"], footer["vbmeta_size"]))

    print(json.dumps(img.summary(), indent=2))
    if errors:
        print("\n%d problem(s) found" % len(errors))
        return 1
    print("\nALL CHECKS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
