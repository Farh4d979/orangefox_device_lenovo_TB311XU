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
# 2. bootable/recovery/minuitwrp/events.cpp: keep TRACKING_ID's release state
# ---------------------------------------------------------------------------
# Protocol B lift packets do not carry ABS_MT_POSITION_X/Y. They carry
#   ABS_MT_TRACKING_ID ffffffff, ABS_MT_TOUCH_MAJOR 0, ABS_MT_WIDTH_MAJOR 0,
#   ABS_MT_PRESSURE 0, BTN_TOUCH UP, SYN_REPORT
# in that order. ABS_MT_TRACKING_ID < 0 sets touchReleaseOnNextSynReport = 2
# and use_tracking_id_negative_as_touch_release = 1, which is the exact pair
# the SYN_REPORT test at line 694 needs:
#   (use_tracking_id_negative_as_touch_release && touchReleaseOnNextSynReport == 2)
# but ABS_MT_TOUCH_MAJOR 0 and ABS_MT_PRESSURE 0, later in the same packet,
# each assign touchReleaseOnNextSynReport = 1 unconditionally. That downgrade
# turns the first half of 694 into
#   (… || touchReleaseOnNextSynReport == 1) && !use_tracking_id_negative_as_touch_release
# which is false, so the TOUCH_RELEASE is never synthesised. The lift packet
# then falls through to the coordinate read with nothing to report, vk_modify
# returns 1, ev_get returns -1, and gui.cpp treats that as "no new touch data"
# -> processHoldAndRepeat(), which is why a tap reaches the GUI as TOUCH_HOLD
# followed by TOUCH_REPEAT forever.
#
# Protocol A devices never set 2 (they never send a negative TRACKING_ID), so
# guarding with "!= 2" leaves them bit-identical: 0 -> 1 and 1 -> 1 exactly as
# before. Verified against OrangeFox fox_12.1 minuitwrp/events.cpp: the only
# two "= 1" sites are ABS_MT_TOUCH_MAJOR and ABS_MT_PRESSURE, and
# touchReleaseOnNextSynReport is a function-local static that no other file
# touches.
EV_CPP = os.path.join('bootable', 'recovery', 'minuitwrp', 'events.cpp')
EV_GUARDED = 'if (touchReleaseOnNextSynReport != 2) touchReleaseOnNextSynReport = 1;'
# The two assignment sites, each anchored on the distinctive comment or case
# label that precedes it, so an upstream reshuffle turns the patch into
# "not applied" instead of editing the wrong assignment.
EV_SITES = (
    # ABS_MT_TOUCH_MAJOR
    ('        case ABS_MT_TOUCH_MAJOR: //30',
     '                touchReleaseOnNextSynReport = 1;'),
    # ABS_MT_PRESSURE
    ('\t\tcase ABS_MT_PRESSURE: //3a',
     '                touchReleaseOnNextSynReport = 1;'),
)


def patch_events_release_clobber(root):
    """Stop the Protocol B lift packet from downgrading 2 to 1."""
    path = os.path.join(root, EV_CPP)
    if not os.path.isfile(path):
        return False, 'not found'
    with open(path, 'r', encoding='utf-8', errors='replace', newline='') as f:
        text = f.read()
    nl = eol_of(text)
    lines = text.splitlines(True)
    bodies = [ln.rstrip(chr(13) + chr(10)) for ln in lines]

    # Count the anchors first. If every anchor is present but no bare "= 1;"
    # remains next to one, the file is already patched: the guard *replaced*
    # the assignment, so searching for the bare line would wrongly report
    # "not found" on a second run.
    present = [a for a, _ in EV_SITES if a in bodies]
    bare = [a for anchor, assignment in EV_SITES
            for a in [anchor] if anchor in bodies and
            any(b == assignment for b in bodies[bodies.index(anchor):bodies.index(anchor) + 16])]
    guards = [b for b in bodies if b.strip() == EV_GUARDED]
    if len(guards) == len(EV_SITES) and not bare:
        return True, 'already patched'
    if guards:
        return False, 'partially patched (%d guard(s), %d site(s))' % (
            len(guards), len(EV_SITES))
    for anchor, _ in EV_SITES:
        if anchor not in present:
            return False, 'anchor not found: %s' % anchor.strip()

    # Locate each site: the anchor line, then the first plain "= 1;" after it.
    targets = []
    for anchor, assignment in EV_SITES:
        start = bodies.index(anchor)
        found = None
        for i in range(start, min(start + 16, len(bodies))):
            if bodies[i] == assignment:
                found = i
                break
        if found is None:
            return False, 'assignment not found after %s' % anchor.strip()
        targets.append(found)


    for i in sorted(targets):
        body = bodies[i]
        indent = body[:len(body) - len(body.lstrip())]
        lines[i] = indent + EV_GUARDED + (lines[i][len(body):] or nl)
    new = ''.join(lines)
    if new == text:
        return False, 'sites found but nothing changed'
    with open(path, 'w', encoding='utf-8', newline='') as f:
        f.write(new)
    return True, 'guarded %d site(s)' % len(targets)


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

# Shape of the two events.cpp sites: the case label, the guard block, and the
# unconditional assignment each one carries.
EV_HEAD = '''        case ABS_MT_TOUCH_MAJOR: //30
            if (ev->value == 0)
            {
#ifndef TW_IGNORE_MAJOR_AXIS_0
                // We're in a touch release, although some devices will still send positions as well
                e->mt_p.x = 0;
                e->mt_p.y = 0;
                touchReleaseOnNextSynReport = 1;
#endif
            }
            break;

\t\tcase ABS_MT_PRESSURE: //3a
                    if (ev->value == 0)
            {
                // We're in a touch release, although some devices will still send positions as well
                e->mt_p.x = 0;
                e->mt_p.y = 0;
                touchReleaseOnNextSynReport = 1;
            }
'''
EV_PATCHED = EV_HEAD.replace(
    '                touchReleaseOnNextSynReport = 1;',
    '                ' + EV_GUARDED)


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

    def _ev_fixture(name, text, newline='\n'):
        if newline != '\n':
            text = text.replace('\n', newline)
        root = os.path.join(work, name)
        path = os.path.join(root, EV_CPP)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'w', encoding='utf-8', newline='') as f:
            f.write(text)
        return root, path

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
    # apply_all runs every registered patch; give events.cpp a valid fixture so
    # this case isolates the one that is expected to be missing.
    _ev_fixture('d', EV_PATCHED)
    check('d counted as missing',
          apply_all(os.path.join(work, 'd'), verbose=False) == 1)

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

    # (h) both sites guarded, nothing else altered.
    root, path = _ev_fixture('h', EV_HEAD)
    ok, why = patch_events_release_clobber(root)
    got = _read(path)
    check('h applied', ok, why)
    check('h both sites guarded', got.count(EV_GUARDED) == 2)
    check('h no bare assignment left',
          '\n                touchReleaseOnNextSynReport = 1;' not in got)
    check('h exact expected text', got == EV_PATCHED)
    check('h line count unchanged',
          len(got.splitlines()) == len(EV_HEAD.splitlines()))
    ok2, why2 = patch_events_release_clobber(root)
    check('h idempotent', ok2 and _read(path) == got, why2)

    # (i) already patched -> untouched.
    root, path = _ev_fixture('i', EV_PATCHED)
    ok, why = patch_events_release_clobber(root)
    check('i already patched', ok and _read(path) == EV_PATCHED, why)

    # (j) one anchor missing -> reported, file untouched.
    broken = EV_HEAD.replace('\t\tcase ABS_MT_PRESSURE: //3a', '')
    root, path = _ev_fixture('j', broken)
    before = _read(path)
    ok, why = patch_events_release_clobber(root)
    check('j missing anchor -> not applied', not ok, why)
    check('j missing anchor -> untouched', _read(path) == before)

    # (k) CRLF file stays CRLF.
    root, path = _ev_fixture('k', EV_HEAD, newline=chr(13) + chr(10))
    ok, why = patch_events_release_clobber(root)
    raw = _read(path)
    check('k crlf applied', ok and raw.count(EV_GUARDED) == 2, why)
    check('k crlf preserved',
          raw.count(chr(10)) == raw.count(chr(13) + chr(10)))

    # (l) missing file -> not applied, not a crash.
    root, _ = _ev_fixture('l', EV_HEAD)
    os.remove(os.path.join(root, EV_CPP))
    ok, why = patch_events_release_clobber(root)
    check('l missing file -> not applied', not ok, why)

    print('selftest: %d failure(s)' % len(failures))
    return 1 if failures else 0


# ---------------------------------------------------------------------------
def apply_all(root, verbose=True):
    """Apply every patch. Returns the number of patches not applied."""
    todo = [
        ('partitionmanager.cpp AID_MEDIA_RW', patch_partitionmanager),
        ('events.cpp release clobber', patch_events_release_clobber),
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
