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
import re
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
# 3. Menu screen density: shrink ONLY the "advanced" page (the screen the
#    bottom-nav Menu button opens), by ~28%, leaving every other screen at
#    stock golden sizing.
# ---------------------------------------------------------------------------
# The bottom nav panel (templates/base.xml base_nav_basic) maps its fourth
# item, @menu_btn, to page "advanced" (pages/advanced.xml). That page is two
# group_list listboxes under two caption headers, inside the shared base_nav
# template (action bar + bottom nav panel, which must stay untouched).
#
# Everything the page uses is shared with other screens, so every shrink
# gets a Menu-dedicated variant instead of editing the shared resource:
#
#   * fonts: button (41) -> button_menu (30), caption (36) -> caption_menu
#     (26). Added to themes/font.xml AND to every sed/font_*.xml template, so
#     a Customization font-size toggle (which regenerates
#     /persist/Fox/.theme/font.xml from a sed template) can never drop them.
#     The Menu fonts deliberately keep the same sizes in all templates: the
#     Menu screen stays shrunk whichever global font size is selected.
#   * styles: group_list -> group_list_menu (iconsize h %bl_h1% (144) -> 104,
#     w 216 -> 156, padding 24 -> 18, font button_menu) and caption ->
#     caption_menu, added to resources/styles.xml.
#   * icons: listbox item icons render at their *native* size (SVG intrinsic
#     size x the image resource's scale attribute), NOT scaled to the
#     iconsize box (gui/scrolllist.cpp RenderItem), while the row height
#     comes from iconsize. Shrinking rows without shrinking icons would
#     overflow them, so each advanced-page icon gets a *_menu variant: same
#     SVG, scale x0.72. The variants are defined in every theme style file
#     (themes/style.xml + themes/styles/{Black,Cream,Dark,Gray,Light}.xml)
#     with the tint/scale derived from that file's own mount_list/kernelsu
#     entries (Cream #413327, Light #202124, Dark #ffe2bd, Black/Gray
#     #FFFFFF), and again in resources/images.xml with the Cream tint as a
#     fallback. Resource lookup is first-match-wins (FindImage scans from
#     begin) and ui.xml loads style.xml before images.xml, so the
#     theme-aware definition wins whenever the effective style defines one;
#     the images.xml copy only serves a stale custom style.xml applied
#     before this build existed.
#   * placements: inside the advanced page only, the second caption/listbox
#     move up by the saved row space (lb1 h %files_np_w% -> 416 = 4x104,
#     caption2 y %row4_3_y% (960) -> 785, lb2 y %row5_1_y% (1020) -> 828,
#     lb2 h %adv_additions_h% (880) -> 832 = 8x104; y values are canvas
#     units at cutout_w=0, this device's OF_STATUS_H default).
#
# Global vars.xml, list_font, fileselector_* styles, lb_l* listbox vars and
# all sed templates other than the two added font lines are untouched.
THEME_DIR = os.path.join('bootable', 'recovery', 'gui', 'theme', 'portrait_hdpi')

# (file under THEME_DIR, button anchor, button_menu line, caption anchor,
#  caption_menu line). Anchors are the exact upstream lines; if upstream
#  changes a font size the anchor stops matching and the patch reports
#  NOT APPLIED instead of editing the wrong line.
MENU_FONT_SPECS = [
    (os.path.join('themes', 'font.xml'),
     '<font name="button" filename="Roboto-Medium.ttf" size="41"/>',
     '<font name="button_menu" filename="Roboto-Medium.ttf" size="30"/>',
     '<font name="caption" filename="GoogleSans-Medium.ttf" size="36"/>',
     '<font name="caption_menu" filename="GoogleSans-Medium.ttf" size="26"/>'),
    (os.path.join('themes', 'sed', 'font_n.xml'),
     '<font name="button" filename="#PRIMARY_FONT_MED#.ttf" size="41"/>',
     '<font name="button_menu" filename="#PRIMARY_FONT_MED#.ttf" size="30"/>',
     '<font name="caption" filename="#SECONDARY_FONT_MED#.ttf" size="36"/>',
     '<font name="caption_menu" filename="#SECONDARY_FONT_MED#.ttf" size="26"/>'),
    (os.path.join('themes', 'sed', 'font_s.xml'),
     '<font name="button" filename="#PRIMARY_FONT_MED#.ttf" size="35"/>',
     '<font name="button_menu" filename="#PRIMARY_FONT_MED#.ttf" size="30"/>',
     '<font name="caption" filename="#SECONDARY_FONT_MED#.ttf" size="30"/>',
     '<font name="caption_menu" filename="#SECONDARY_FONT_MED#.ttf" size="26"/>'),
    (os.path.join('themes', 'sed', 'font_b.xml'),
     '<font name="button" filename="#PRIMARY_FONT_MED#.ttf" size="46"/>',
     '<font name="button_menu" filename="#PRIMARY_FONT_MED#.ttf" size="30"/>',
     '<font name="caption" filename="#SECONDARY_FONT_MED#.ttf" size="36"/>',
     '<font name="caption_menu" filename="#SECONDARY_FONT_MED#.ttf" size="26"/>'),
]

# (original icon name in themes/styles/*.xml, SVG filename, scale group).
# 'std' icons ship at scale 3.25, 'small' (android/kernelsu) at 2.00; the
# Menu variants derive their scale from the same file's own entries.
MENU_ICONS = [
    ('mount_list', 'SVG/Icons/check_list.svg', 'std'),
    ('partitions', 'SVG/Icons/partitions.svg', 'std'),
    ('devices', 'SVG/Icons/devices.svg', 'std'),
    ('restart', 'SVG/Icons/restart.svg', 'std'),
    ('wrench', 'SVG/Icons/wrench.svg', 'std'),
    ('wand_shine', 'SVG/Icons/wand_shine.svg', 'std'),
    ('android', 'SVG/Icons/apatch.svg', 'small'),
    ('kernelsu', 'SVG/Icons/kernelsu.svg', 'small'),
    ('addons', 'SVG/Icons/addons.svg', 'std'),
    ('apps_box', 'SVG/Icons/apps.svg', 'std'),
    ('overview', 'SVG/Icons/overview.svg', 'std'),
    ('other', 'SVG/Icons/other.svg', 'std'),
]
MENU_SCALE_FACTOR = 0.72
MENU_STYLE_FILES = [os.path.join('themes', 'style.xml')] + [
    os.path.join('themes', 'styles', n) for n in
    ('Black.xml', 'Cream.xml', 'Dark.xml', 'Gray.xml', 'Light.xml')]
MENU_IMAGES_ANCHOR = ('<image name="cursor" '
                      'filename="Default/Other/cursor" retainaspect="1"/>')
MENU_PAGE_START = '<page name="advanced">'
MENU_PAGE_END = '<page name="part_manage">'


def _read_text(path):
    with open(path, 'r', encoding='utf-8', errors='replace', newline='') as f:
        return f.read()


def _write_text(path, text):
    with open(path, 'w', encoding='utf-8', newline='') as f:
        f.write(text)


def _body(line):
    return line.rstrip(chr(13) + chr(10))


def _insert_after(text, anchor, new_bodies):
    """Insert new_bodies (no line endings) after the first line whose
    stripped body equals anchor. Returns the new text, or None."""
    lines = text.splitlines(True)
    nl = eol_of(text)
    for i, ln in enumerate(lines):
        body = _body(ln)
        if body.strip() == anchor:
            ending = ln[len(body):] or nl
            indent = body[:len(body) - len(body.lstrip())]
            lines[i + 1:i + 1] = [indent + s + ending for s in new_bodies]
            return ''.join(lines)
    return None


def patch_menu_fonts(root):
    """Add button_menu/caption_menu to font.xml and every sed template."""
    planned = {}
    for rel, b_anchor, b_new, c_anchor, c_new in MENU_FONT_SPECS:
        path = os.path.join(root, THEME_DIR, rel)
        if not os.path.isfile(path):
            return False, 'not found: %s' % rel
        text = _read_text(path)
        has_b = 'name="button_menu"' in text
        has_c = 'name="caption_menu"' in text
        if has_b and has_c:
            continue
        if has_b or has_c:
            return False, 'partially patched: %s' % rel
        t = _insert_after(text, b_anchor, [b_new])
        if t is None:
            return False, 'button anchor not found: %s' % rel
        t = _insert_after(t, c_anchor, [c_new])
        if t is None:
            return False, 'caption anchor not found: %s' % rel
        planned[path] = t
    for path, t in planned.items():
        _write_text(path, t)
    if planned:
        return True, 'added button_menu/caption_menu to %d font file(s)' % len(planned)
    return True, 'already patched'


def patch_menu_styles(root):
    """Add caption_menu and group_list_menu styles to resources/styles.xml."""
    path = os.path.join(root, THEME_DIR, 'resources', 'styles.xml')
    if not os.path.isfile(path):
        return False, 'not found: resources/styles.xml'
    text = _read_text(path)
    has_cap = '<style name="caption_menu">' in text
    has_grp = '<style name="group_list_menu">' in text
    if has_cap and has_grp:
        return True, 'already patched'
    if has_cap or has_grp:
        return False, 'partially patched: resources/styles.xml'
    nl = eol_of(text)
    lines = text.splitlines(True)
    bodies = [_body(ln) for ln in lines]

    def block(name):
        try:
            start = bodies.index('\t\t<style name="%s">' % name)
        except ValueError:
            return None
        for j in range(start + 1, len(bodies)):
            if bodies[j].strip() == '</style>':
                return start, j
        return None

    cap = block('caption')
    grp = block('group_list')
    if cap is None or grp is None:
        return False, 'caption/group_list style block not found'
    cap_bodies = bodies[cap[0]:cap[1] + 1]
    cap_menu = [b.replace('<style name="caption">', '<style name="caption_menu">')
                .replace('<font resource="caption"', '<font resource="caption_menu"')
                for b in cap_bodies]
    grp_bodies = bodies[grp[0]:grp[1] + 1]
    grp_menu = []
    for b in grp_bodies:
        b = b.replace('<style name="group_list">', '<style name="group_list_menu">')
        b = b.replace('<iconsize w="216" h="%bl_h1%" padding="24"/>',
                      '<iconsize w="156" h="104" padding="18"/>')
        b = b.replace('<font resource="button"', '<font resource="button_menu"')
        grp_menu.append(b)
    if grp_menu == grp_bodies or cap_menu == cap_bodies:
        return False, 'style anchors found but variants unchanged'
    # Insert the later block (group_list) first so the caption indices hold.
    ending = lines[grp[1]][len(bodies[grp[1]]):] or nl
    lines[grp[1] + 1:grp[1] + 1] = [b + ending for b in grp_menu]
    ending = lines[cap[1]][len(bodies[cap[1]]):] or nl
    lines[cap[1] + 1:cap[1] + 1] = [b + ending for b in cap_menu]
    _write_text(path, ''.join(lines))
    return True, 'added caption_menu/group_list_menu styles'


def _menu_icon_lines(tint, scale_std, scale_small):
    out = []
    for orig, filename, group in MENU_ICONS:
        scale = scale_std if group == 'std' else scale_small
        out.append('<image name="%s_menu" filename="%s" retainaspect="1" '
                   'tint="%s" scale="%s"/>' % (orig, filename, tint, scale))
    return out


def _fmt_scale(value):
    s = '%.2f' % value
    return s.rstrip('0').rstrip('.') if '.' in s else s


def _attr(line, name):
    m = re.search(r'%s="([^"]+)"' % name, line)
    return m.group(1) if m else None


def patch_menu_style_icons(root):
    """Add *_menu icons to every theme style file, tint/scale derived from
    that file's own mount_list/kernelsu entries."""
    planned = {}
    for rel in MENU_STYLE_FILES:
        path = os.path.join(root, THEME_DIR, rel)
        if not os.path.isfile(path):
            return False, 'not found: %s' % rel
        text = _read_text(path)
        if 'name="mount_list_menu"' in text:
            if all('name="%s_menu"' % o in text for o, _, _ in MENU_ICONS):
                continue
            return False, 'partially patched: %s' % rel
        anchor = None
        anchor_idx = None
        lines = text.splitlines(True)
        bodies = [_body(ln) for ln in lines]
        ksu_scale = None
        for i, b in enumerate(bodies):
            if anchor_idx is None and b.strip().startswith('<image name="mount_list"'):
                anchor_idx = i
                anchor = b
            if ksu_scale is None and b.strip().startswith('<image name="kernelsu"'):
                ksu_scale = _attr(b, 'scale')
        if anchor_idx is None:
            return False, 'mount_list anchor not found: %s' % rel
        tint = _attr(anchor, 'tint')
        std_scale = _attr(anchor, 'scale')
        if tint is None or std_scale is None or ksu_scale is None:
            return False, 'mount_list/kernelsu tint/scale not found: %s' % rel
        new_lines = _menu_icon_lines(
            tint, _fmt_scale(float(std_scale) * MENU_SCALE_FACTOR),
            _fmt_scale(float(ksu_scale) * MENU_SCALE_FACTOR))
        t = _insert_after(text, anchor.strip(), new_lines)
        if t is None:
            return False, 'mount_list anchor lost: %s' % rel
        planned[path] = t
    for path, t in planned.items():
        _write_text(path, t)
    if planned:
        return True, 'added *_menu icons to %d style file(s)' % len(planned)
    return True, 'already patched'


def patch_menu_images_fallback(root):
    """Add *_menu icons to resources/images.xml (Cream tint). These are
    shadowed by the style-file definitions (first-match-wins, style.xml
    loads first) and only serve a stale custom style.xml."""
    path = os.path.join(root, THEME_DIR, 'resources', 'images.xml')
    if not os.path.isfile(path):
        return False, 'not found: resources/images.xml'
    text = _read_text(path)
    if 'name="mount_list_menu"' in text:
        if all('name="%s_menu"' % o in text for o, _, _ in MENU_ICONS):
            return True, 'already patched'
        return False, 'partially patched: resources/images.xml'
    new_lines = ['<!-- Menu (advanced page) shrunk icon variants: same SVGs, '
                 'scale x0.72 of the style.xml originals; fallback for a stale '
                 'custom style.xml (theme style definitions load first and win) -->']
    new_lines += _menu_icon_lines('#413327', _fmt_scale(3.25 * MENU_SCALE_FACTOR),
                                  _fmt_scale(2.00 * MENU_SCALE_FACTOR))
    t = _insert_after(text, MENU_IMAGES_ANCHOR, new_lines)
    if t is None:
        return False, 'cursor anchor not found: resources/images.xml'
    _write_text(path, t)
    return True, 'added *_menu icon fallbacks to resources/images.xml'


def patch_menu_page(root):
    """Shrink the advanced page itself: Menu-only styles/fonts/icons and
    compacted placements, scoped to the <page name="advanced"> slice."""
    path = os.path.join(root, THEME_DIR, 'pages', 'advanced.xml')
    if not os.path.isfile(path):
        return False, 'not found: pages/advanced.xml'
    text = _read_text(path)
    try:
        start = text.index(MENU_PAGE_START)
        end = text.index(MENU_PAGE_END)
    except ValueError:
        return False, 'advanced/part_manage page boundary not found'
    sl = text[start:end]
    menu_markers = ('style="group_list_menu"', 'style="caption_menu"',
                    'res="mount_list_menu"', 'y="785"', 'h="416"')
    stock_markers = ('style="group_list"', 'style="caption"',
                     'h="%files_np_w%"', 'y="%row4_3_y%"', 'y="%row5_1_y%"',
                     'h="%adv_additions_h%"')
    if all(m in sl for m in menu_markers) and not any(m in sl for m in stock_markers):
        return True, 'already patched'
    if any(m in sl for m in menu_markers):
        return False, 'partially patched: pages/advanced.xml'

    def rep(s, old, new, expect):
        if s.count(old) != expect:
            return None
        return s.replace(old, new)

    for old, new, expect in (
            ('style="caption"', 'style="caption_menu"', 2),
            ('style="group_list"', 'style="group_list_menu"', 2),
            ('h="%files_np_w%"', 'h="416"', 1),
            ('y="%row4_3_y%"', 'y="785"', 1),
            ('y="%row5_1_y%"', 'y="828"', 1),
            ('h="%adv_additions_h%"', 'h="832"', 1)):
        sl2 = rep(sl, old, new, expect)
        if sl2 is None:
            return False, 'anchor count mismatch for %s' % old
        sl = sl2
    for orig, _, _ in MENU_ICONS:
        expect = 2 if orig == 'wand_shine' else 1
        sl2 = rep(sl, 'res="%s"' % orig, 'res="%s_menu"' % orig, expect)
        if sl2 is None:
            return False, 'icon res="%s" count mismatch' % orig
        sl = sl2
    _write_text(path, text[:start] + sl + text[end:])
    return True, 'shrunk advanced page (Menu screen) only'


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

    def _menu_files():
        """Minimal shaped copies of every file the Menu patches target."""
        files = {}
        for rel, b_anchor, _bn, c_anchor, _cn in MENU_FONT_SPECS:
            files[rel] = ('<recovery>\n\t<resources>\n\t\t%s\n\t\t%s\n'
                          '\t</resources>\n</recovery>\n' % (b_anchor, c_anchor))
        files[os.path.join('resources', 'styles.xml')] = (
            '\t\t<style name="caption">\n'
            '\t\t\t<font resource="caption" color="%text%"/>\n'
            '\t\t</style>\n'
            '\t\t<style name="group_list">\n'
            '\t\t\t<background color="%background%"/>\n'
            '\t\t\t<group arrowresource="arrow_r" color="%groupitems_clr%"/>\n'
            '\t\t\t<iconsize w="216" h="%bl_h1%" padding="24"/>\n'
            '\t\t\t<font resource="button" spacing="%fileselector_spacing%" color="%text_menu%"/>\n'
            '\t\t</style>\n')
        tints = {os.path.join('themes', 'style.xml'): '#413327',
                 os.path.join('themes', 'styles', 'Black.xml'): '#FFFFFF',
                 os.path.join('themes', 'styles', 'Cream.xml'): '#413327',
                 os.path.join('themes', 'styles', 'Dark.xml'): '#ffe2bd',
                 os.path.join('themes', 'styles', 'Gray.xml'): '#FFFFFF',
                 os.path.join('themes', 'styles', 'Light.xml'): '#202124'}
        for rel, tint in tints.items():
            files[rel] = (
                '<recovery>\n\t<resources>\n'
                '\t\t<image name="mount_list" filename="SVG/Icons/check_list.svg" retainaspect="1" tint="%s" scale="3.25"/>\n'
                '\t\t<image name="kernelsu" filename="SVG/Icons/kernelsu.svg" retainaspect="1" tint="%s" scale="2.00"/>\n'
                '\t</resources>\n</recovery>\n' % (tint, tint))
        files[os.path.join('resources', 'images.xml')] = (
            '<recovery>\n\t<resources>\n'
            '        <image name="cursor" filename="Default/Other/cursor" retainaspect="1"/>\n'
            '\t</resources>\n</recovery>\n')
        icons = ''.join('\t\t\t\t\t<icon res="%s"/>\n' % o
                        for o, _, _ in MENU_ICONS + [('wand_shine', '', '')])
        files[os.path.join('pages', 'advanced.xml')] = (
            '<recovery>\n\t<pages>\n'
            '\t\t<page name="advanced">\n'
            '\t\t\t<text style="caption">\n'
            '\t\t\t\t<placement x="%gl_text_x%" y="%row0_a_y%"/>\n'
            '\t\t\t</text>\n'
            '\t\t\t<listbox style="group_list">\n'
            '\t\t\t\t<placement x="0" y="%row1_1a_y%" w="%screen_w%" h="%files_np_w%"/>\n'
            + icons +
            '\t\t\t</listbox>\n'
            '\t\t\t<text style="caption">\n'
            '\t\t\t\t<placement x="%gl_text_x%" y="%row4_3_y%"/>\n'
            '\t\t\t</text>\n'
            '\t\t\t<listbox style="group_list">\n'
            '\t\t\t\t<placement x="0" y="%row5_1_y%" w="%screen_w%" h="%adv_additions_h%"/>\n'
            '\t\t\t</listbox>\n'
            '\t\t</page>\n'
            '\t\t<page name="part_manage">\n'
            '\t\t\t<text style="caption">stock caption</text>\n'
            '\t\t\t<listbox style="group_list">\n'
            '\t\t</page>\n'
            '\t</pages>\n</recovery>\n')
        return files

    def _menu_fixture(name, files, newline='\n'):
        root = os.path.join(work, name)
        for rel, text in files.items():
            if newline != '\n':
                text = text.replace('\n', newline)
            path = os.path.join(root, THEME_DIR, rel)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, 'w', encoding='utf-8', newline='') as f:
                f.write(text)
        return root

    def _menu_read(root, rel):
        with open(os.path.join(root, THEME_DIR, rel), 'r', encoding='utf-8',
                  newline='') as f:
            return f.read()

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
    # apply_all runs every registered patch; give events.cpp and the Menu
    # files valid (already-patched) fixtures so this case isolates the one
    # that is expected to be missing.
    _ev_fixture('d', EV_PATCHED)
    _menu_fixture('d', _menu_files())
    for _fn in (patch_menu_fonts, patch_menu_styles, patch_menu_style_icons,
                patch_menu_images_fallback, patch_menu_page):
        _fn(os.path.join(work, 'd'))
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

    # (m) Menu patches apply to shaped fixtures; Dark tint derived per-file,
    #     advanced page slice only, other pages untouched.
    _menu_fixture('m', _menu_files())
    mroot = os.path.join(work, 'm')
    results = [fn(mroot) for fn in (patch_menu_fonts, patch_menu_styles,
                                    patch_menu_style_icons,
                                    patch_menu_images_fallback, patch_menu_page)]
    check('m all menu patches applied', all(ok for ok, _ in results),
          str(results))
    fontx = _menu_read(mroot, os.path.join('themes', 'font.xml'))
    check('m font.xml menu fonts added once',
          fontx.count('name="button_menu"') == 1 and
          'size="30"' in fontx and fontx.count('name="caption_menu"') == 1)
    sed_s = _menu_read(mroot, os.path.join('themes', 'sed', 'font_s.xml'))
    check('m sed/font_s menu fonts added',
          'name="button_menu"' in sed_s and 'name="caption_menu"' in sed_s)
    dark = _menu_read(mroot, os.path.join('themes', 'styles', 'Dark.xml'))
    check('m Dark menu icons use Dark tint',
          'name="mount_list_menu"' in dark and 'tint="#ffe2bd"' in dark and
          'scale="2.34"' in dark and 'scale="1.44"' in dark)
    cream = _menu_read(mroot, os.path.join('themes', 'styles', 'Cream.xml'))
    check('m Cream menu icons use Cream tint',
          'name="mount_list_menu"' in cream and 'tint="#413327"' in cream)
    adv = _menu_read(mroot, os.path.join('pages', 'advanced.xml'))
    sl = adv[adv.index(MENU_PAGE_START):adv.index(MENU_PAGE_END)]
    check('m advanced slice shrunk',
          sl.count('style="group_list_menu"') == 2 and
          sl.count('style="caption_menu"') == 2 and 'y="785"' in sl and
          'h="416"' in sl and 'res="mount_list_menu"' in sl)
    check('m part_manage page untouched',
          adv[adv.index(MENU_PAGE_END):] ==
          _menu_files()[os.path.join('pages', 'advanced.xml')][
              _menu_files()[os.path.join('pages', 'advanced.xml')].index(MENU_PAGE_END):])

    # (n) Menu patches are idempotent: second run changes nothing.
    def _snapshot(root):
        snap = {}
        for dirpath, _dirs, names in os.walk(root):
            for nm in names:
                p = os.path.join(dirpath, nm)
                with open(p, 'rb') as f:
                    snap[p] = f.read()
        return snap

    before = _snapshot(mroot)
    results2 = [fn(mroot) for fn in (patch_menu_fonts, patch_menu_styles,
                                     patch_menu_style_icons,
                                     patch_menu_images_fallback, patch_menu_page)]
    check('n menu patches idempotent',
          all(ok for ok, _ in results2) and _snapshot(mroot) == before,
          str(results2))

    # (o) missing font anchor -> not applied, and no font file is written.
    files_o = _menu_files()
    rel0 = os.path.join('themes', 'font.xml')
    files_o[rel0] = files_o[rel0].replace('size="41"', 'size="99"')
    _menu_fixture('o', files_o)
    oroot = os.path.join(work, 'o')
    ok, why = patch_menu_fonts(oroot)
    check('o missing anchor -> not applied', not ok, why)
    check('o no font file written',
          'button_menu' not in _menu_read(
              oroot, os.path.join('themes', 'sed', 'font_n.xml')))

    # (p) CRLF fixtures stay CRLF through every Menu patch.
    _menu_fixture('p', _menu_files(), newline=chr(13) + chr(10))
    proot = os.path.join(work, 'p')
    results_p = [fn(proot) for fn in (patch_menu_fonts, patch_menu_styles,
                                      patch_menu_style_icons,
                                      patch_menu_images_fallback, patch_menu_page)]
    praw = _menu_read(proot, os.path.join('themes', 'font.xml'))
    check('p crlf applied', all(ok for ok, _ in results_p), str(results_p))
    check('p crlf preserved',
          praw.count(chr(10)) == praw.count(chr(13) + chr(10)) and
          'name="button_menu"' in praw)

    # (q) partially patched font file -> not applied, untouched.
    files_q = _menu_files()
    files_q[rel0] = files_q[rel0].replace(
        '\n', '\n\t\t<font name="button_menu" filename="Roboto-Medium.ttf" size="30"/>\n', 1)
    _menu_fixture('q', files_q)
    qroot = os.path.join(work, 'q')
    q_before = _menu_read(qroot, rel0)
    ok, why = patch_menu_fonts(qroot)
    check('q partial -> not applied', not ok and _menu_read(qroot, rel0) == q_before, why)

    # (r) missing styles.xml -> not applied, not a crash.
    _menu_fixture('r', _menu_files())
    rroot = os.path.join(work, 'r')
    os.remove(os.path.join(rroot, THEME_DIR, 'resources', 'styles.xml'))
    ok, why = patch_menu_styles(rroot)
    check('r missing file -> not applied', not ok, why)

    print('selftest: %d failure(s)' % len(failures))
    return 1 if failures else 0


# ---------------------------------------------------------------------------
def apply_all(root, verbose=True):
    """Apply every patch. Returns the number of patches not applied."""
    todo = [
        ('partitionmanager.cpp AID_MEDIA_RW', patch_partitionmanager),
        ('events.cpp release clobber', patch_events_release_clobber),
        ('menu fonts (font.xml + sed templates)', patch_menu_fonts),
        ('menu styles (caption_menu/group_list_menu)', patch_menu_styles),
        ('menu icons in theme styles', patch_menu_style_icons),
        ('menu icons fallback (images.xml)', patch_menu_images_fallback),
        ('menu page (advanced.xml)', patch_menu_page),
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
