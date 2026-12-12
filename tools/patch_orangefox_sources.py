#!/usr/bin/env python3
#
# Copyright (C) 2026 The OrangeFox Recovery Project
#
# SPDX-License-Identifier: GPL-3.0-only
#
# patch_orangefox_sources.py - apply the few fixes that this build needs to the
# OrangeFox sources fetched by orangefox_sync.sh, idempotently.
#
# Those projects (bootable/recovery, build/soong, ...) are not part of this
# device tree, so nothing here can be expressed as an Android.mk include or a
# BoardConfig flag when the fix has to be *inside* another project's source.
# Each patch below:
#
#   * is anchored on the exact upstream text, so an upstream change turns it
#     into "not applied" instead of a wrong edit,
#   * is a no-op when the fix is already there (re-runs, re-syncs),
#   * never fails silently: every patch that was not applied is printed, and
#     --strict turns that into a non-zero exit (what the build uses, because a
#     missing patch is exactly the compile error this exists to prevent).
#
# usage: patch_orangefox_sources.py --root TREE [--strict]
#        patch_orangefox_sources.py --selftest WORKDIR
#
import os
import sys

# ---------------------------------------------------------------------------
# 1. bootable/recovery/partitionmanager.cpp: AID_MEDIA_RW
# ---------------------------------------------------------------------------
# TWPartitionManager::Run_Backup() and ::Format_Data() pass AID_MEDIA_RW to
# TWFunc::Create_Dir_Recursive(). The identifier reaches that translation unit
# only through a transitive include, and CI run 49034054662 proved that it does
# not always do so:
#   partitionmanager.cpp:1361:74: error: use of undeclared identifier 'AID_MEDIA_RW'
# (1361:88, 4773:96, 4773:110). The header is therefore included by the file
# that uses the constant. It is inserted only when the file uses AID_MEDIA_RW,
# does not already include the header, and still carries one of the include
# lines the anchor was verified against; otherwise nothing is written.
PM_CPP = os.path.join('bootable', 'recovery', 'partitionmanager.cpp')
PM_INCLUDE = '#include <private/android_filesystem_config.h>'
PM_USES = 'AID_MEDIA_RW'
# Anchors verified against OrangeFox fox_12.1 partitionmanager.cpp. Two are
# listed so that upstream touching one unrelated include does not turn the
# patch into "not applied".
PM_ANCHORS = (
    '#include "adbbu/libtwadbbu.hpp"',
    '#include "twrpTWFunc.hpp"',
)


def eol_of(text):
    """The line ending to write: whatever the file already uses.

    Character codes are spelled out on purpose. Upstream files here are LF, but
    a file that arrives with CRLF (a Windows checkout, a patched vendor tree)
    must not end up with mixed endings: a stray CR before the newline would
    make the inserted line a continuation of the anchor's preprocessor
    directive.
    """
    cr = chr(13)
    lf = chr(10)
    return cr + lf if (cr + lf) in text else lf


def patch_partitionmanager(root):
    path = os.path.join(root, PM_CPP)
    if not os.path.isfile(path):
        return False, 'not found'
    # newline='' on read as well as write: universal-newline mode would turn
    # every CRLF into LF on the way in, and the file would be written back with
    # endings it never had.
    with open(path, 'r', encoding='utf-8', errors='replace', newline='') as f:
        text = f.read()
    if PM_INCLUDE in text:
        return True, 'already patched'
    if PM_USES not in text:
        return True, 'does not use %s; nothing to do' % PM_USES
    anchor = None
    for a in PM_ANCHORS:
        if a in text:
            anchor = a
            break
    if anchor is None:
        return False, 'no include anchor found (%s)' % ', '.join(PM_ANCHORS)
    nl = eol_of(text)
    crlf = chr(13) + chr(10)
    out = []
    done = False
    for line in text.splitlines(True):
        body = line.rstrip(chr(13) + chr(10))
        ending = line[len(body):]
        if not done and body == anchor:
            if not ending:
                ending = nl
            out.append(body + ending)
            out.append(PM_INCLUDE + nl)
            done = True
        else:
            out.append(line)
    new = ''.join(out)
    if new == text:
        return False, 'anchor found but not inserted'
    with open(path, 'w', encoding='utf-8', newline='') as f:
        f.write(new)
    return True, 'inserted %s after %s' % (PM_INCLUDE, anchor)


# ---------------------------------------------------------------------------
# selftest: prove the patch logic on fixtures before it ever touches a tree
# ---------------------------------------------------------------------------
# The fixtures below are shaped like the real files: the same include block
# with the same anchor lines, and the two AID_MEDIA_RW call sites that failed
# in CI. Each case starts from a clean copy, runs the patch, and checks the
# result and that a second run changes nothing (idempotence).
SELFTEST_HEAD = '''/*
 * Copyright (C) 2020 The OrangeFox Recovery Project
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <fcntl.h>
#include <sys/stat.h>
#include <sys/types.h>
#include <sys/wait.h>
#include <vector>

#include "twrp-functions.hpp"
#include "twrpTWFunc.hpp"
#include "twrpDU.hpp"
#include "adbbu/libtwadbbu.hpp"
#include "commander.hpp"

#include <private/android_filesystem_config.h>

extern "C" {
#include "cutils/properties.h"
}

bool TWPartitionManager::Run_Backup(void) {
	Create_Dir_Recursive("/data/media/0/TWRP", 0777, AID_MEDIA_RW, AID_MEDIA_RW);
	return true;
}

bool TWPartitionManager::Format_Data(void) {
	Create_Dir_Recursive("/data/media/0", 0777, AID_MEDIA_RW, AID_MEDIA_RW);
	return true;
}
'''
SELFTEST_NO_AFC = SELFTEST_HEAD.replace(
    '#include <private/android_filesystem_config.h>' + '\n', '')


def _write_fixture(work, text, newline='\n'):
    if newline != '\n':
        text = text.replace('\n', newline)
    root = os.path.join(work, 'root')
    path = os.path.join(root, PM_CPP)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w', encoding='utf-8', newline='') as f:
        f.write(text)
    return root, path


def _read(path):
    with open(path, 'r', encoding='utf-8', newline='') as f:
        return f.read()


def selftest(work):
    import shutil
    shutil.rmtree(work, ignore_errors=True)
    os.makedirs(work)
    failures = []

    def check(name, cond, detail=''):
        print('selftest: %-46s %s%s' % (name, 'ok' if cond else 'FAIL',
                                        '' if cond else '  ' + detail))
        if not cond:
            failures.append(name)

    # (a) fresh copy, no include -> inserted once, after the anchor, and the
    #     include ends up before the first use.
    root, path = _write_fixture(os.path.join(work, 'a'), SELFTEST_NO_AFC)
    ok, why = patch_partitionmanager(root)
    got = _read(path)
    check('a applied', ok, why)
    check('a include before first use',
          got.index(PM_INCLUDE) < got.index(PM_USES))
    check('a include right after anchor',
          (PM_ANCHORS[0] + '\n' + PM_INCLUDE) in got)
    check('a include exactly once', got.count(PM_INCLUDE) == 1)
    check('a only one line added',
          len(got.splitlines()) == len(SELFTEST_NO_AFC.splitlines()) + 1)
    ok2, why2 = patch_partitionmanager(root)
    check('a idempotent', ok2 and _read(path) == got, why2)

    # (b) header already included -> not touched at all.
    root, path = _write_fixture(os.path.join(work, 'b'), SELFTEST_HEAD)
    ok, why = patch_partitionmanager(root)
    check('b already patched', ok and _read(path) == SELFTEST_HEAD, why)

    # (c) a source that does not use AID_MEDIA_RW -> nothing to do.
    root, path = _write_fixture(os.path.join(work, 'c'),
                                SELFTEST_NO_AFC.replace(PM_USES, '1023'))
    ok, why = patch_partitionmanager(root)
    check('c unused constant untouched',
          ok and _read(path).count(PM_INCLUDE) == 0, why)

    # (d) no anchor at all -> reported as not applied, file untouched.
    root, path = _write_fixture(os.path.join(work, 'd'),
                                SELFTEST_NO_AFC.replace(PM_ANCHORS[0], '')
                                .replace(PM_ANCHORS[1], ''))
    before = _read(path)
    ok, why = patch_partitionmanager(root)
    check('d no anchor -> not applied', not ok, why)
    check('d no anchor -> untouched', _read(path) == before)
    check('d counted as missing', apply_all(root, verbose=False) == 1)

    # (e) second anchor alone is enough.
    only_second = SELFTEST_NO_AFC.replace(PM_ANCHORS[0], '')
    root, path = _write_fixture(os.path.join(work, 'e'), only_second)
    ok, why = patch_partitionmanager(root)
    got = _read(path)
    check('e fallback anchor applied',
          ok and (PM_ANCHORS[1] + '\n' + PM_INCLUDE) in got, why)

    # (f) CRLF file stays CRLF, no mixed endings.
    root, path = _write_fixture(os.path.join(work, 'f'), SELFTEST_NO_AFC,
                                newline=chr(13) + chr(10))
    ok, why = patch_partitionmanager(root)
    raw = _read(path)
    check('f crlf applied', ok, why)
    check('f crlf preserved',
          raw.count(PM_INCLUDE + chr(13) + chr(10)) == 1 and
          raw.count(chr(10)) == raw.count(chr(13) + chr(10)))

    # (g) missing file -> not applied, not a crash.
    root, _ = _write_fixture(os.path.join(work, 'g'), SELFTEST_NO_AFC)
    os.remove(os.path.join(root, PM_CPP))
    ok, why = patch_partitionmanager(root)
    check('g missing file -> not applied', not ok, why)

    print('selftest: %d failure(s)' % len(failures))
    return 1 if failures else 0


# ---------------------------------------------------------------------------
def apply_all(root, verbose=True):
    """Apply every patch. Returns the number of patches not applied."""
    todo = [
        ('partitionmanager.cpp AID_MEDIA_RW', patch_partitionmanager),
    ]
    missing = 0
    for name, fn in todo:
        try:
            ok, why = fn(root)
        except OSError as e:
            ok, why = False, 'I/O error: %s' % e
        if verbose:
            print('patch: %-38s %s (%s)' % (name, 'ok' if ok else 'NOT APPLIED', why))
        if not ok:
            missing += 1
    return missing


def main(argv):
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument('--root', default='.')
    ap.add_argument('--strict', action='store_true')
    ap.add_argument('--selftest', metavar='WORKDIR')
    args = ap.parse_args(argv)
    if args.selftest:
        return selftest(args.selftest)
    missing = apply_all(args.root)
    if args.strict and missing:
        print('E: %d source patch(es) could not be applied; the build would '
              'fail. Check the upstream file against the anchors above.' % missing,
              file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
