#!/usr/bin/env python3
#
# Copyright (C) 2026 The OrangeFox Recovery Project
#
# SPDX-License-Identifier: GPL-3.0-only
#
# vendor_boot_tool.py - unpack / repack Android vendor_boot images
# (boot header v3 / v4, vendor ramdisk fragments, AVB footer).
#
# The Lenovo Tab K10 Gen 2 (TB311XU) ships its recovery as the second vendor
# ramdisk fragment (type RECOVERY, name "recovery") of a header v4
# vendor_boot.img.  AOSP writes only the recovery fragment when
# BOARD_INCLUDE_RECOVERY_RAMDISK_IN_VENDOR_BOOT is set, and that image is not
# usable on this device: the stock PLATFORM fragment (kernel modules, MTK init
# scripts, fstab.mt6768) must stay.  This tool keeps every stock fragment byte
# for byte, replaces only the recovery ramdisk and rebuilds the header, the
# ramdisk table and the AVB footer.
#
# Header v4 layout (mkbootimg, 2128 bytes):
#    0  magic[8]            "VNDRBOOT"
#    8  header_version u32
#   12  page_size u32
#   16  kernel_addr u64
#   24  vendor_ramdisk_size u32
#   28  cmdline[2048]
# 2076  tags_addr u32
# 2080  name[16]
# 2096  header_size u32
# 2100  dtb_size u32
# 2104  dtb_addr u64
# 2112  vendor_ramdisk_table_size u32
# 2116  vendor_ramdisk_table_entry_num u32
# 2120  vendor_ramdisk_table_entry_size u32
# 2124  bootconfig_size u32
#
# Fragment table entry (108 bytes):
#    0  size u32, 4 offset u32 (relative to the vendor ramdisk), 8 type u32,
#   12  name[32], 44 board_id[32]
#
# Image layout:
#   header (padded to page_size) | vendor ramdisk (fragments concatenated)
#   | dtb (padded) | table (padded) | bootconfig (padded) | zeroes
#   | AVB footer (64 bytes, only if the stock image had one)
#
# Usage:
#   vendor_boot_tool.py info IMAGE
#   vendor_boot_tool.py extract IMAGE [-o DIR] [--raw]
#   vendor_boot_tool.py repack --stock STOCK --out OUT
#     [--recovery-ramdisk FILE_OR_DIR] [--compress lz4|gzip|zstd|none]
#     [--pad-to SIZE] [--no-avb]
#
import argparse
import hashlib
import json
import os
import stat
import struct
import subprocess
import sys
import tempfile

PAGE_DEFAULT = 4096
V3_HEADER_SIZE = 2112
V4_HEADER_SIZE = 2128
TABLE_ENTRY_SIZE = 108

TYPE_NONE = 0
TYPE_PLATFORM = 1
TYPE_RECOVERY = 2
TYPE_DLKM = 3
TYPE_NAMES = {TYPE_NONE: "NONE", TYPE_PLATFORM: "PLATFORM",
              TYPE_RECOVERY: "RECOVERY", TYPE_DLKM: "DLKM"}

MAGIC_LZ4_LEGACY = b"\x02\x21\x4c\x18"
MAGIC_LZ4_FRAME = b"\x04\x22\x4d\x18"
MAGIC_GZIP = b"\x1f\x8b"
MAGIC_ZSTD = b"\x28\xb5\x2f\xfd"
MAGIC_XZ = b"\xfd7zXZ\x00"


def align(value, page):
    return (value + page - 1) // page * page


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def detect_compression(data):
    if data.startswith(MAGIC_LZ4_LEGACY):
        return "lz4_legacy"
    if data.startswith(MAGIC_LZ4_FRAME):
        return "lz4_frame"
    if data.startswith(MAGIC_GZIP):
        return "gzip"
    if data.startswith(MAGIC_ZSTD):
        return "zstd"
    if data.startswith(MAGIC_XZ):
        return "xz"
    if data[:6] in (b"070701", b"070702"):
        return "none"
    return "unknown"


def lz4_decompress_py(data):
    """Pure python LZ4 decompressor (legacy block format and modern frames)."""
    if data.startswith(MAGIC_LZ4_FRAME):
        return _lz4_frame_decompress(data)
    return _lz4_legacy_decompress(data)


def _lz4_legacy_decompress(data):
    """lz4_legacy (magic 0x184C2102): a chain of size prefixed blocks.

    The last 64 KiB of every block stay addressable for the following block,
    which is where a fixed HSIZE=64 KiB shared prefix stream puts everything
    it refers back to."""
    pos = 4
    out = bytearray()
    history = b""
    while pos + 4 <= len(data):
        size = int.from_bytes(data[pos:pos + 4], "little")
        pos += 4
        if size == 0:
            break
        block = data[pos:pos + size]
        pos += size
        out += _lz4_block_decompress(block, history)
        history = bytes(out[-64 << 10:])
    return bytes(out)


def _lz4_block_decompress(data, history=b""):
    """One raw lz4 sequence, following `history` in the (virtual) window."""
    out = bytearray()
    hist = len(history)
    pos = 0
    n = len(data)
    while pos < n:
        token = data[pos]
        pos += 1
        literal = token >> 4
        if literal == 15:
            while True:
                b = data[pos]
                pos += 1
                literal += b
                if b != 255:
                    break
        out += data[pos:pos + literal]
        pos += literal
        if pos >= n:
            break
        offset = data[pos] | (data[pos + 1] << 8)
        pos += 2
        if offset == 0:
            raise ValueError("lz4: zero match offset")
        length = token & 0x0F
        if length == 15:
            while True:
                b = data[pos]
                pos += 1
                length += b
                if b != 255:
                    break
        length += 4
        match = len(out) - offset  # position in history + out coordinates
        if match < -hist:
            raise ValueError("lz4: match offset %d before the window (%d)"
                             % (offset, hist))
        for i in range(length):
            g = match + i
            out.append(history[g + hist] if g < 0 else out[g])
    return bytes(out)


def _lz4_frame_decompress(data):
    """Minimal LZ4 frame reader (what "lz4 -12" produces)."""
    pos = 0
    out = bytearray()
    magic = int.from_bytes(data[0:4], "little")
    if magic != 0x184D2204:
        raise ValueError("lz4: bad frame magic")
    pos = 4
    flg = data[pos]
    pos += 1
    bd = data[pos]
    pos += 1
    if flg & 0x08:
        pos += 8  # content size
    if flg & 0x01:
        pos += 4  # dictionary id
    pos += 1  # header checksum
    block_independent = bool(flg & 0x20)
    while pos + 4 <= len(data):
        block_size = int.from_bytes(data[pos:pos + 4], "little")
        pos += 4
        if block_size == 0:
            break
        raw = bool(block_size & 0x80000000)
        block_size &= 0x7FFFFFFF
        block = data[pos:pos + block_size]
        pos += block_size
        if raw:
            out += block
        elif block_independent:
            out += _lz4_block_decompress(block)
        else:
            # linked blocks may reference the previous 64 KiB of output
            out += _lz4_block_decompress(block, bytes(out[-65536:]))
        if flg & 0x10:
            pos += 4  # block checksum
    return bytes(out)
def run_filter(cmd, data):
    """Run a compressor / decompressor that reads stdin and writes stdout."""
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE)
    out, err = proc.communicate(data)
    if proc.returncode != 0:
        raise SystemExit("%s failed: %s" % (" ".join(cmd), err.decode("utf-8", "replace").strip()))
    return out


def decompress(data, kind=None):
    kind = kind or detect_compression(data)
    if kind == "none":
        return data
    if kind in ("lz4_legacy", "lz4_frame"):
        return lz4_decompress_py(data)
    if kind == "gzip":
        return run_filter(["gzip", "-dc"], data)
    if kind == "zstd":
        return run_filter(["zstd", "-dc"], data)
    if kind == "xz":
        return run_filter(["xz", "-dc"], data)
    raise SystemExit("unknown compression (%s), cannot decompress" % kind)


def compress(data, kind):
    if kind in (None, "auto", "none"):
        return data
    if kind in ("lz4", "lz4_legacy"):
        # AOSP legacy lz4 block format, exactly what mkbootfs | lz4 -l produces
        return run_filter(["lz4", "-l", "-12", "--favor-decSpeed", "-c", "-"], data)
    if kind == "lz4_frame":
        return run_filter(["lz4", "-12", "-c", "-"], data)
    if kind == "gzip":
        return run_filter(["gzip", "-9", "-c"], data)
    if kind == "zstd":
        return run_filter(["zstd", "-19", "-c", "-"], data)
    if kind == "xz":
        return run_filter(["xz", "-9", "-c", "-"], data)
    raise SystemExit("unsupported compression: %s" % kind)


# ---------------------------------------------------------------- cpio writer
def _newc(name, mode, ino, data=b"", nlink=1):
    namez = name.encode() + b"\x00"
    header = b"070701"
    header += b"%08x" % ino
    header += b"%08x" % mode
    header += b"%08x" % 0            # uid
    header += b"%08x" % 0            # gid
    header += b"%08x" % nlink
    header += b"%08x" % 0            # mtime
    header += b"%08x" % len(data)
    header += b"%08x" % 0            # devmajor
    header += b"%08x" % 0            # devminor
    header += b"%08x" % 0            # rdevmajor
    header += b"%08x" % 0            # rdevminor
    header += b"%08x" % len(namez)
    header += b"%08x" % 0            # check
    out = header + namez
    out += b"\x00" * ((4 - len(out) % 4) % 4)
    out += data
    out += b"\x00" * ((4 - len(data) % 4) % 4)
    return out


def dangling_links(links, existing):
    """[(rel, resolved_target)] for links whose target is not here.

    links: {rel: target} as os.readlink() reports them, with '/' separators.
    existing: {rel: S_IF*}. An absolute target is a path in the booted system,
    a relative one is a sibling of the link inside the ramdisk; both are
    looked up by name, which is what lets /system -> /system_root and
    /odm/etc -> /vendor/odm/etc resolve. Only a target that is in neither set
    is unresolvable.
    """
    kinds = {rel.rstrip('/') for rel in existing}
    dirs = {rel.rstrip('/') for rel in existing if existing[rel] == stat.S_IFDIR}
    out = []
    for rel, target in links.items():
        if target.startswith('/'):
            resolved = target.lstrip('/')
        else:
            resolved = os.path.join(os.path.dirname(rel), target)
        resolved = os.path.normpath(resolved).replace(os.sep, '/')
        if resolved == '.':
            resolved = ''
        if resolved in kinds:
            continue
        if target.endswith('/') and resolved in dirs:
            continue
        out.append((rel, resolved))
    return out


def cpio_from_dir(root):
    root = os.path.abspath(root)
    if not os.path.isdir(root):
        raise SystemExit("not a directory: %s" % root)
    entries = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames.sort()
        for name in sorted(dirnames) + sorted(filenames):
            full = os.path.join(dirpath, name)
            rel = os.path.relpath(full, root).replace(os.sep, '/')
            entries.append((rel, full))
    # A ramdisk is a tree of symlinks (system/etc/init -> system/etc/init/hw,
    # system_ext -> /system/system_ext), and a file that is imported by name
    # is only found through one of them. A link whose target is in the tree
    # but reaches it as a folder, or is not here at all, means the file would
    # be packed and never read. Not fatal: stock ramdisks carry links into
    # paths that are only mounts at boot, and the build owns them; the
    # warning names them so the USB rc can be checked against it.
    links = {}
    kinds = {}
    for rel, full in entries:
        st = os.lstat(full)
        if stat.S_ISLNK(st.st_mode):
            links[rel] = os.readlink(full)
            kinds[rel] = stat.S_IFLNK
        elif stat.S_ISDIR(st.st_mode):
            kinds[rel] = stat.S_IFDIR
        else:
            kinds[rel] = stat.S_IFREG
    broken = dangling_links(links, kinds)
    if broken:
        sys.stderr.write("warning: %d symlink(s) do not resolve inside the "
                         "ramdisk: %s\n"
                         % (len(broken),
                            ", ".join("%s -> %s" % (r, t) for r, t in broken[:10])))
    entries.sort(key=lambda e: (e[0].count('/'), e[0]))

    buf = []
    ino = 1
    for rel, full in entries:
        st = os.lstat(full)
        if stat.S_ISLNK(st.st_mode):
            buf.append(_newc(rel, stat.S_IFLNK | 0o777, ino, os.readlink(full).encode()))
        elif stat.S_ISDIR(st.st_mode):
            buf.append(_newc(rel, stat.S_IFDIR | (st.st_mode & 0o777), ino))
        elif stat.S_ISREG(st.st_mode):
            mode = stat.S_IFREG | (st.st_mode & 0o777)
            if not mode & 0o111:
                mode &= ~0o111
            with open(full, "rb") as f:
                buf.append(_newc(rel, mode, ino, f.read()))
        else:
            sys.stderr.write("skipping special file: %s\n" % rel)
            continue
        ino += 1
    buf.append(_newc("TRAILER!!!", 0, 0))
    out = b"".join(buf)
    return out + b"\x00" * ((512 - len(out) % 512) % 512)


# ------------------------------------------------------------------- parsing
class VendorBoot(object):
    def __init__(self, path):
        self.path = path
        with open(path, "rb") as f:
            self.data = f.read()
        d = self.data
        if d[:8] != b"VNDRBOOT":
            raise SystemExit("not a vendor_boot image: %s" % path)
        self.magic = d[:8]
        self.header_version = struct.unpack_from("<I", d, 8)[0]
        self.page_size = struct.unpack_from("<I", d, 12)[0] or PAGE_DEFAULT
        if self.header_version not in (3, 4):
            raise SystemExit("unsupported vendor_boot header v%d" % self.header_version)
        # vendor_boot keeps both addresses 32-bit in v3 and v4
        self.kernel_addr = struct.unpack_from("<I", d, 16)[0]
        self.ramdisk_addr = struct.unpack_from("<I", d, 20)[0]
        self.vendor_ramdisk_size = struct.unpack_from("<I", d, 24)[0]
        self.cmdline = d[28:28 + 2048].split(b"\x00")[0].decode("utf-8", "replace")
        self.tags_addr = struct.unpack_from("<I", d, 2076)[0]
        self.name = d[2080:2080 + 16].split(b"\x00")[0].decode("utf-8", "replace")
        self.header_size = struct.unpack_from("<I", d, 2096)[0] or V4_HEADER_SIZE
        self.dtb_size = struct.unpack_from("<I", d, 2100)[0]
        self.dtb_addr = struct.unpack_from("<Q", d, 2104)[0]
        self.table_size = struct.unpack_from("<I", d, 2112)[0]
        self.table_num = struct.unpack_from("<I", d, 2116)[0]
        self.table_entry_size = struct.unpack_from("<I", d, 2120)[0]
        self.bootconfig_size = struct.unpack_from("<I", d, 2124)[0]

        off = align(self.header_size, self.page_size)
        self.vendor_ramdisk_offset = off
        self.vendor_ramdisk = d[off:off + self.vendor_ramdisk_size]
        off = align(off + self.vendor_ramdisk_size, self.page_size)
        self.dtb_offset = off
        self.dtb = d[off:off + self.dtb_size]
        off = align(off + self.dtb_size, self.page_size)
        self.table_offset = off
        self.table_raw = d[off:off + self.table_size]
        off = align(off + self.table_size, self.page_size)
        self.bootconfig_offset = off
        self.bootconfig = d[off:off + self.bootconfig_size]
        self.content_size = align(off + self.bootconfig_size, self.page_size)
        self.fragments = self._parse_table()

    def _parse_table(self):
        frags = []
        if not self.table_size:
            # pre-table image: the whole vendor ramdisk is one PLATFORM fragment
            frags.append({"size": len(self.vendor_ramdisk), "offset": 0,
                          "type": TYPE_PLATFORM, "name": "", "board_id": "",
                          "data": self.vendor_ramdisk})
            return frags
        entry = self.table_entry_size or TABLE_ENTRY_SIZE
        for i in range(self.table_num):
            e = self.table_raw[i * entry:(i + 1) * entry]
            size, offset, ftype = struct.unpack_from("<III", e, 0)
            name = e[12:12 + 32].split(b"\x00")[0].decode("utf-8", "replace")
            board = e[44:44 + 64].rstrip(b"\x00")
            board_id = board.hex() if board else ""
            frags.append({"size": size, "offset": offset, "type": ftype,
                          "name": name, "board_id": board_id,
                          "data": self.vendor_ramdisk[offset:offset + size]})
        return frags

    def avb_footer(self):
        if len(self.data) < 64:
            return None
        footer = self.data[-64:]
        if footer[:4] != b"AVBf":
            return None
        _, major, minor, orig_size, vbmeta_off, vbmeta_size = struct.unpack(">4s2L3Q", footer[:36])
        return {"version_major": major, "version_minor": minor,
                "original_image_size": orig_size,
                "vbmeta_offset": vbmeta_off, "vbmeta_size": vbmeta_size}

    def summary(self):
        out = {
            "path": self.path,
            "size": len(self.data),
            "sha256": sha256_file(self.path),
            "header_version": self.header_version,
            "header_size": self.header_size,
            "page_size": self.page_size,
            "kernel_addr": "0x%x" % self.kernel_addr,
            "ramdisk_addr": "0x%x" % self.ramdisk_addr,
            "tags_addr": "0x%x" % self.tags_addr,
            "dtb_addr": "0x%x" % self.dtb_addr,
            "cmdline": self.cmdline,
            "vendor_ramdisk_size": self.vendor_ramdisk_size,
            "dtb_size": self.dtb_size,
            "bootconfig_size": self.bootconfig_size,
            "table_size": self.table_size,
            "table_num": self.table_num,
            "table_entry_size": self.table_entry_size,
            "content_size": self.content_size,
            "fragments_offsets": {"vendor_ramdisk": self.vendor_ramdisk_offset,
                                  "dtb": self.dtb_offset,
                                  "table": self.table_offset,
                                  "bootconfig": self.bootconfig_offset},
            "fragments": [
                {"index": i, "type": f["type"], "type_name": TYPE_NAMES.get(f["type"], "?"),
                 "name": f["name"], "board_id": f["board_id"],
                 "offset": f["offset"], "size": f["size"],
                 "compression": detect_compression(f["data"])}
                for i, f in enumerate(self.fragments)
            ],
        }
        footer = self.avb_footer()
        if footer:
            out["avb_footer"] = footer
        return out


# ------------------------------------------------------------------- writing
def build_header(img, vendor_ramdisk_size, dtb_size, table_size, table_num,
                 table_entry_size, bootconfig_size):
    page = img.page_size
    if img.header_version < 4:
        raise SystemExit("only header v4 images can be written")
    buf = bytearray(img.data[:img.header_size])
    if len(buf) < V4_HEADER_SIZE:
        buf.extend(b"\x00" * (V4_HEADER_SIZE - len(buf)))
    struct.pack_into("<I", buf, 8, img.header_version)
    struct.pack_into("<I", buf, 12, page)
    struct.pack_into("<I", buf, 16, img.kernel_addr)
    struct.pack_into("<I", buf, 20, img.ramdisk_addr)
    struct.pack_into("<I", buf, 24, vendor_ramdisk_size)
    struct.pack_into("<I", buf, 2076, img.tags_addr)
    struct.pack_into("<I", buf, 2096, img.header_size)
    struct.pack_into("<I", buf, 2100, dtb_size)
    struct.pack_into("<Q", buf, 2104, img.dtb_addr)
    struct.pack_into("<I", buf, 2112, table_size)
    struct.pack_into("<I", buf, 2116, table_num)
    struct.pack_into("<I", buf, 2120, table_entry_size)
    struct.pack_into("<I", buf, 2124, bootconfig_size)
    return bytes(buf) + b"\x00" * (align(len(buf), page) - len(buf))


def write_image(img, fragments, dtb, bootconfig, out_path, pad_to, keep_avb):
    page = img.page_size
    vr = b"".join(f["data"] for f in fragments)

    table_entries = []
    offset = 0
    for f in fragments:
        name = f["name"].encode()
        board_id = bytes.fromhex(f["board_id"]) if f["board_id"] else b""
        e = struct.pack("<III", len(f["data"]), offset, f["type"])
        e += name + b"\x00" * (32 - len(name))
        e += board_id + b"\x00" * (64 - len(board_id))
        table_entries.append(e)
        offset += len(f["data"])
    table = b"".join(table_entries)

    header = build_header(img, len(vr), len(dtb), len(table),
                          len(table_entries), TABLE_ENTRY_SIZE, len(bootconfig))
    body = bytearray(header + vr)
    body += b"\x00" * (align(len(body), page) - len(body))
    body += dtb
    body += b"\x00" * (align(len(body), page) - len(body))
    body += table
    if bootconfig:
        body += b"\x00" * (align(len(body), page) - len(body))
        body += bootconfig
    body += b"\x00" * (align(len(body), page) - len(body))
    content_size = len(body)

    footer = img.avb_footer()
    vbmeta_blob = b""
    vbmeta_offset = 0
    if keep_avb and footer and footer["vbmeta_size"]:
        # The stock image carries an appended (chained) vbmeta right after the
        # bootconfig, without page padding.  Keep its shape and move it along
        # with the new content size.
        vbmeta_offset = content_size
        vbmeta_blob = img.data[footer["vbmeta_offset"]:footer["vbmeta_offset"] + footer["vbmeta_size"]]

    total = pad_to or max(content_size + len(vbmeta_blob), len(img.data))
    if total < content_size + len(vbmeta_blob):
        raise SystemExit("content (%d bytes) does not fit into %d bytes" % (content_size, total))
    out = bytearray(body)
    out += vbmeta_blob
    out += b"\x00" * (total - len(out))

    if keep_avb and footer:
        # Reuse the stock vbmeta placement and only fix original_image_size.
        # The AVB hash descriptors for vendor_boot live in vbmeta, whose private
        # key we do not have; verification has to be disabled on the device.
        struct.pack_into(">4s2L3Q", out, total - 64, b"AVBf",
                         footer["version_major"], footer["version_minor"],
                         content_size, vbmeta_offset, len(vbmeta_blob))

    with open(out_path, "wb") as f:
        f.write(bytes(out))
    return {
        "out": out_path,
        "size": total,
        "content_size": content_size,
        "vendor_ramdisk_size": len(vr),
        "dtb_size": len(dtb),
        "table_size": len(table),
        "bootconfig_size": len(bootconfig),
        "avb_footer": bool(keep_avb and footer),
        "avb_vbmeta_size": len(vbmeta_blob),
        "sha256": sha256_file(out_path),
    }


# ---------------------------------------------------------------------- main
def cmd_info(args):
    print(json.dumps(VendorBoot(args.image).summary(), indent=2))


def cmd_extract(args):
    img = VendorBoot(args.image)
    outdir = args.output or os.path.splitext(args.image)[0] + "_unpacked"
    os.makedirs(outdir, exist_ok=True)
    written = []
    for i, frag in enumerate(img.fragments):
        base = os.path.join(outdir, "%d_%s_%s" % (i, TYPE_NAMES.get(frag["type"], "frag").lower(),
                                                  frag["name"] or "unnamed"))
        with open(base, "wb") as f:
            f.write(frag["data"])
        written.append(base)
        if not args.raw:
            with open(base + ".cpio", "wb") as f:
                f.write(decompress(frag["data"]))
            written.append(base + ".cpio")
    for extra, data in (("dtb.img", img.dtb), ("bootconfig", img.bootconfig)):
        path = os.path.join(outdir, extra)
        with open(path, "wb") as f:
            f.write(data)
        written.append(path)
    with open(os.path.join(outdir, "header.json"), "w") as f:
        json.dump(img.summary(), f, indent=2)
    written.append(os.path.join(outdir, "header.json"))
    print("\n".join(written))


def cmd_repack(args):
    stock = VendorBoot(args.stock)
    if stock.header_version < 4:
        raise SystemExit("stock image is vendor_boot v%d, header v4 is required" % stock.header_version)

    # A recovery ramdisk must never become the PLATFORM (type 1) fragment:
    # first stage init unpacks type 1 *unconditionally* as the vendor ramdisk,
    # regardless of androidboot.force_normal_boot, while type 2 (RECOVERY) is
    # only unpacked when the bootloader decided to boot recovery.  Replacing
    # PLATFORM with a recovery ramdisk makes every normal boot die at
    # "Failed to create FirstStageMount : failed to read default fstab for
    # first stage mount" and then "Kernel panic - not syncing: Attempted to
    # kill init!".
    if args.keep_platform:
        platform = [f for f in stock.fragments if f["type"] == TYPE_PLATFORM]
        recovery = [f for f in stock.fragments if f["type"] == TYPE_RECOVERY]
        others = [f for f in stock.fragments if f["type"] not in (TYPE_PLATFORM, TYPE_RECOVERY)]
        if not platform:
            raise SystemExit("--keep-platform requested but the stock image has no PLATFORM fragment")
        fragments = platform + recovery + others
    else:
        fragments = [dict(f) for f in stock.fragments]

    rec_index = next((i for i, f in enumerate(fragments) if f["type"] == TYPE_RECOVERY), None)
    if rec_index is None:
        # A vendor_boot without a RECOVERY fragment is fine when the fixed
        # layout keeps room for one; the build script always passes one.
        if not args.keep_platform:
            raise SystemExit("stock image has no RECOVERY fragment - cannot repack")

    if args.recovery_ramdisk:
        path = args.recovery_ramdisk
        if os.path.isdir(path):
            # `extract` writes the fragments as plain files into the output
            # directory next to the page-aligned .cpio copies and the dtb, so
            # repacking that directory as a tree would pack the compressed
            # fragments and header.json into the ramdisk.
            frag = "%d_%s_%s" % (rec_index, TYPE_NAMES[TYPE_RECOVERY].lower(),
                                 stock.fragments[rec_index]["name"] or "unnamed")
            if os.path.isfile(os.path.join(path, frag)):
                raise SystemExit("E: %s is `extract` output, not an unpacked ramdisk (it "
                                 "holds %s). Unpack that file first, then pass the "
                                 "directory it unpacks to." % (path, frag))
            data = compress(cpio_from_dir(path), args.compress or "lz4")
        else:
            with open(path, "rb") as f:
                blob = f.read()
            if detect_compression(blob) == "none":
                data = compress(blob, args.compress or "lz4")
            else:
                data = blob
        fragments[rec_index]["data"] = data
        fragments[rec_index]["size"] = len(data)

    result = write_image(stock, fragments, stock.dtb, stock.bootconfig, args.out,
                         args.pad_to or len(stock.data), not args.no_avb)
    print(json.dumps(result, indent=2))


def _cpio_entries(data):
    """Yield (name, mode, body) for a newc cpio archive.

    The archives here are walkable but not reliably 4-byte padded (MediaTek's
    mkbootfs omits the data padding), so resynchronise on the next magic
    instead of assuming the alignment.
    """
    pos = 0
    while True:
        i = data.find(b"070701", pos)
        if i < 0 or i + 110 > len(data):
            return
        try:
            mode = int(data[i + 14:i + 22], 16)
            fsize = int(data[i + 54:i + 62], 16)
            nsize = int(data[i + 94:i + 102], 16)
        except ValueError:
            pos = i + 6
            continue
        if not 0 < nsize < 1024:
            pos = i + 6
            continue
        name = data[i + 110:i + 110 + nsize - 1].decode("utf-8", "surrogateescape")
        # The name is followed by padding to a 4-byte boundary; getting this
        # wrong shifts every file body by 1-3 bytes (a corrupted fstab is
        # silently written and first-stage init cannot parse it).
        body_start = i + 110 + nsize
        body_start += (4 - body_start % 4) % 4
        body = data[body_start:body_start + fsize]
        yield name, mode, body
        pos = body_start + fsize


def cmd_seed_fstab(args):
    """Copy the first-stage files of the stock RECOVERY fragment into a ramdisk.

    The bootloader concatenates the vendor_boot fragments on *every* boot, not
    just in recovery mode: the stock RECOVERY fragment carries
    first_stage_ramdisk/fstab.mt8786 and normal boot dies in first-stage init
    ("Failed to create FirstStageMount : failed to read default fstab", then
    "Kernel panic - not syncing: Attempted to kill init!") without it.  The
    PLATFORM fragment only has fstab.mt6768, while ro.hardware is mt8786.
    """
    stock = VendorBoot(args.stock)
    rec = None
    for frag in stock.fragments:
        if frag["type"] == 2:
            rec = frag
            break
    if rec is None:
        raise SystemExit("E: %s has no RECOVERY fragment" % args.stock)

    data = decompress(rec["data"])
    if isinstance(data, tuple):
        data = data[0]

    wanted = args.prefix
    seeded = []
    for name, mode, body in _cpio_entries(data):
        if not name.startswith(wanted) or name == "TRAILER!!!":
            continue
        dest = os.path.join(args.root, name)
        fmt = mode & 0o170000
        if fmt == 0o040000:                      # directory
            os.makedirs(dest, exist_ok=True)
            seeded.append((name + "/", -1))
        elif fmt == 0o120000:                    # symlink
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            if os.path.lexists(dest):
                os.remove(dest)
            os.symlink(body.decode("utf-8", "surrogateescape"), dest)
            seeded.append((name, len(body)))
        else:                                    # regular file
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            with open(dest, "wb") as f:
                f.write(body)
            os.chmod(dest, mode & 0o7777)
            seeded.append((name, len(body)))

    if not seeded:
        raise SystemExit("E: the stock RECOVERY fragment has no %s* entries" % wanted)
    for name, size in seeded:
        if size < 0:
            print("    seeded %-48s (directory)" % name)
        else:
            print("    seeded %-48s %d bytes" % (name, size))


def main():
    ap = argparse.ArgumentParser(description="Android vendor_boot unpack/repack")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("info")
    p.add_argument("image")
    p.set_defaults(func=cmd_info)

    p = sub.add_parser("extract")
    p.add_argument("image")
    p.add_argument("-o", "--output")
    p.add_argument("--raw", action="store_true", help="keep fragments compressed")
    p.set_defaults(func=cmd_extract)

    p = sub.add_parser("repack")
    p.add_argument("--stock", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--recovery-ramdisk", help="compressed ramdisk or an unpacked cpio directory")
    p.add_argument("--keep-platform", action="store_true",
                   help="keep the stock PLATFORM (type 1) fragment byte for byte and only "
                        "replace RECOVERY (type 2); required for normal boot to work")
    p.add_argument("--compress", choices=["lz4", "lz4_frame", "gzip", "zstd", "xz", "none"])
    p.add_argument("--pad-to", type=int, help="final image size (default: stock size)")
    p.add_argument("--no-avb", action="store_true", help="do not write an AVB footer")
    p.set_defaults(func=cmd_repack)

    p = sub.add_parser("seed-fstab",
                       help="copy the stock first-stage files into an unpacked ramdisk")
    p.add_argument("--stock", required=True)
    p.add_argument("--root", required=True, help="unpacked recovery ramdisk directory")
    p.add_argument("--prefix", default="first_stage_ramdisk/")
    p.set_defaults(func=cmd_seed_fstab)

    args = ap.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
