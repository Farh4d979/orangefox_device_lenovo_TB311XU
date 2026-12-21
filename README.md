# OrangeFox Recovery for the Lenovo Tab K10 Gen 2 (TB311XU)

[![Build](https://github.com/Farh4d979/orangefox_device_lenovo_TB311XU/actions/workflows/orangefox.yml/badge.svg)](https://github.com/Farh4d979/orangefox_device_lenovo_TB311XU/actions/workflows/orangefox.yml)

Unofficial [OrangeFox Recovery](https://orangefox.download/) device tree for the
**Lenovo Tab K10 Gen 2, model TB311XU**.

| | |
|---|---|
| SoC | MediaTek Helio G85 / MT6768 (4× Cortex-A75 + 4× Cortex-A55) |
| Board / platform / hardware | `tb8786p1_64_k66` / `mt6768` / `mt8786` |
| Firmware | Android 16, `BP2A.250605.031.A3`, build `37.529.261024W` |
| Kernel | GKI 6.6, boot header v4 |
| Display | 1200×1920 LCD, 240 dpi, backlight 0–4095 |
| Storage | Virtual A/B, dynamic partitions in an 11 GiB `super` (`lenovo_dynamic_partitions`) |
| Recovery | RECOVERY ramdisk fragment (type 2) of the 64 MiB `vendor_boot` — there is no recovery partition |

## Status

- **Default branch: `fox_12.1`** — the R12.0-based tree (OrangeFox `fox_12.1` manifest on an AOSP 12.1 / Android 12.1 base). This is the branch all current work lands on and the one CI builds.
- The old `fox_16.0` branch is historical: `fox_16.0` needs >16 GiB for its Soong build, which does not fit the GitHub Actions runner (or this host), and the repack strategy below only needs a 12.1 recovery ramdisk to test boot/display/touch on the stock 6.6 GKI kernel. **Do not build from `fox_16.0`.**
- Latest verified build: **Beta‑42** (commit `e96f0d5`), artifact `vendor_boot_orangefox.img`, 67,108,864 bytes, SHA‑256 `b92253baac7173ff969243695e23b5cd54b521776485292c86929de93f348b77`.
- Verified on-device: recovery boot, touchscreen, ADB, FBE decryption, brightness, logical-partition handling, Menu-screen density build, and FastbootD (`is-userspace: yes`, logical-partition flashing by suffixed name).

## How the image is assembled

The device keeps its recovery inside `vendor_boot`, not in its own partition. The stock 64 MiB header‑v4 image is:

| # | type | name | contents |
|---|------|------|----------|
| 0 | 1 PLATFORM | — | kernel modules, MTK init bits, `fstab.mt6768` |
| 1 | 2 RECOVERY | `recovery` | stock recovery ramdisk (replaced by OrangeFox) |

AOSP's `vendorbootimage` would emit only the RECOVERY fragment, which cannot boot this device: first-stage init unpacks the PLATFORM fragment on **every** boot, and normal Android dies in `FirstStageMount` without the stock `first_stage_ramdisk/fstab.mt8786` that only the stock RECOVERY fragment carries. The workflow therefore builds the OrangeFox ramdisk and repacks it into the stock image (`tools/vendor_boot_tool.py repack --keep-platform`): PLATFORM fragment, DTB, bootconfig (empty) and the chained vbmeta blob stay byte-identical to stock; only the RECOVERY fragment (legacy LZ4 `lz4 -l -12`) is swapped. The output is exactly 67,108,864 bytes with a regenerated header/table/AVB footer layout. `tools/verify_vendor_boot.py` enforces all of this — plus fragment order/alignment, ramdisk contents, full `DT_NEEDED` closure, the USB gadget invariants, and the boot-HAL impl presence — on every build.

No kernel sources or vendor blobs are needed: the kernel and modules stay in the stock PLATFORM fragment; the recovery ramdisk is built entirely from OrangeFox/AOSP sources.

## Building

CI is the intended build path (`.github/workflows/orangefox.yml`, “OrangeFox TB311XU”):

- Triggers on pushes to `fox_12.1` (markdown-only changes ignored) or manual *Run workflow* dispatch (`fox_branch=12.1`, `Beta`/`crypto`, 4 jobs by default).
- Syncs with the official `orangefox_sync.sh --branch 12.1`, clones this tree to `device/lenovo/TB311XU`, runs `tools/selftest.sh`, creates swap headroom on `/mnt` (not `/`), applies `tools/patch_orangefox_sources.py --strict`, then `mka vendorbootimage`, trims the ramdisk, seeds the first-stage fstab, repacks into stock `vendor_boot`, and verifies before uploading `OrangeFox-TB311XU-Beta-<N>` (image + checksums) and `TB311XU-logs-<N>`.

Local builds are not recommended: a full OrangeFox sync + Soong build needs far more RAM than a typical workstation has (this project's host froze repeatedly trying). If you do build locally, use a Linux machine with ≥32 GB RAM and a large `out/` volume, and expect the identical pipeline in `tools/build_vendor_boot.sh`.

Useful local checks (pure Python, no build needed):

```bash
python3 tools/patch_orangefox_sources.py --selftest /tmp/patch-selftest
python3 tools/patch_orangefox_sources.py --root <aosp-tree> --strict   # run twice: second run must be a no-op
python3 tools/verify_vendor_boot.py --image <vendor_boot_orangefox.img> --stock prebuilt/vendor_boot_stock.img
```

## Flashing

```bash
fastboot getvar current-slot            # e.g. a
fastboot flash vendor_boot_<slot> vendor_boot_orangefox.img
fastboot reboot recovery
```

- Flash **only the active slot** and leave the inactive slot untouched as a fallback (the image is a complete `vendor_boot`; `FLASH.txt` in the artifact repeats this with restore instructions). Check `current-slot` first — flashing a slot your bootloader doesn't boot from makes it look like nothing changed.
- As with any custom recovery, verified-boot verification has to be disabled once (patched `vbmeta` matching your ROM) if it isn't already.
- Rollback: flash the stock `vendor_boot` for your ROM build (or the archived golden Beta‑38 image in the project workspace) to the same slot, then `fastboot reboot recovery`.
- Do not flash this image to `boot` or `init_boot`.

## FastbootD

Reboot into userspace fastboot with `adb reboot fastboot` or the GUI's Reboot → Fastboot. FastbootD is fully wired in `recovery/root/init.recovery.usb.rc`:

- Gadget: `ffs.adb` and `ffs.fastboot` functions on the single `musb-hdrc` gadget; ADB presents as Lenovo `17EF:7EF1`, FastbootD switches to standard AOSP `18D1:4EE0` (bound by the stock Google driver on Windows).
- `adb reboot fastboot` → `fastboot getvar is-userspace` answers `yes`; `fastboot reboot recovery` restores ADB cleanly.
- Logical partitions resolve by suffixed name (`system_a`, `vendor_a`, …); with `has-slot`/`current-slot` answering correctly the host tool appends the suffix itself, so `fastboot flash system …` reaches the device as `system_a`. Quirk to know: AOSP fastbootd's `getvar partition-size:<name>` / `is-logical:<name>` handlers don't append the suffix themselves — query the suffixed name if you need those two values.

## Fixes that live in this tree

Everything device-specific that upstream OrangeFox gets wrong for this tablet is applied by `tools/patch_orangefox_sources.py` (anchored, idempotent, `--strict` in CI) or by files in this tree:

- **Touchscreen:** the Himax Protocol‑B lift packet (`ABS_MT_TOUCH_MAJOR 0` / `ABS_MT_PRESSURE 0`) downgraded `touchReleaseOnNextSynReport` from 2 to 1 in `minuitwrp/events.cpp`, so `TOUCH_RELEASE` was never synthesized and every tap became a drag/repeat. The patch guards both assignment sites (`!= 2`), leaving Protocol‑A untouched.
- **`AID_MEDIA_RW`** undeclared in `partitionmanager.cpp` (transitive-include flake): the patch includes the header directly.
- **Menu screen density:** only the `advanced` page (the bottom-nav Menu screen) is shrunk ~28% — dedicated `button_menu`/`caption_menu` fonts (also present in every `sed/font_*` template so a Customization toggle can't drop them), `group_list_menu`/`caption_menu` styles, and `*_menu` icon variants at ×0.72 scale with per-theme tints derived from each style file. Global fonts, `list_font`, fileselector and settings listboxes are stock.
- **USB gadget:** one configfs gadget owned by `init.recovery.usb.rc` (upstream's default USB init is excluded): Lenovo VID/PID `17EF:7EF1` for ADB (with Microsoft OS descriptors), configfs flag raised in `on post-fs-data` after the functionfs mounts, MTP downgraded to ADB (`TW_EXCLUDE_MTP`), and the FastbootD bind rule above. `setprop sys.usb.ffs.ready` is never raised by init — only reset to 0 on `config=none` teardown, exactly like upstream.
- **Boot HAL:** the ramdisk ships the generic AOSP HIDL impl (`android.hardware.boot@1.2-impl.recovery` → `/system/lib64/hw/android.hardware.boot@1.0-impl-1.2.so`, static `libboot_control`) plus `android.hardware.fastboot@1.1-impl-mock`, an `@1.0` VINTF fragment, and an eager `start boot-hal-1-2` on `init.svc.hwservicemanager=running`. This tablet's A/B metadata is standard AOSP `bootloader_control` in `misc`@2048 (`BCAB`, active slot `_a`), so the generic impl reads it natively — previously the service died in ~1 s (`LegacySupport: Could not get passthrough implementation`), fastbootd cached a null bootctrl handle, and unsuffixed logical partitions stopped resolving.
- **Display:** `TW_MAX_BRIGHTNESS := 4095` (panel is 0–4095; the old 255 default rendered at ~6% and persisted through `.foxs`).
- **Ramdisk trim + verification:** `tools/trim_recovery_ramdisk.py` strips the ramdisk to fit the 64 MiB slot and a `DT_NEEDED`-closure check in the verifier guarantees no trimmed library can reach the device as a linker crash behind the boot logo; `seed-fstab` copies the stock `first_stage_ramdisk/fstab.mt8786` into the built ramdisk so normal Android still boots.

## Repository layout

```
device/lenovo/TB311XU/
├── .github/workflows/orangefox.yml   CI build (see above)
├── BoardConfig.mk                    platform, vendor_boot v4 layout, OrangeFox flags
├── device.mk                         product packages (incl. boot/fastboot HAL impls)
├── twrp_TB311XU.mk / fox_TB311XU.mk  product / OrangeFox UI split
├── recovery.fstab                     fs_mgr v2 fstab (EROFS logicals, FBE /data)
├── recovery/root/                     rc files shipped into the ramdisk root
│   ├── init.recovery.usb.rc           ADB + FastbootD configfs gadget
│   ├── vendor/etc/vintf/manifest/android.hardware.boot@1.0.xml
│   └── …                              stock MTK rc files (plpath, health, boot service)
├── prebuilt/                          stock vendor_boot.img (repack base) + stock DTB
└── tools/
    ├── vendor_boot_tool.py            unpack/repack/seed-fstab for header-v4 vendor_boot
    ├── verify_vendor_boot.py          full image + ramdisk invariant checker (CI gate)
    ├── trim_recovery_ramdisk.py       ramdisk trim + library-closure guard
    ├── patch_orangefox_sources.py     anchored upstream patches (+ --selftest)
    ├── build_vendor_boot.sh           the CI build pipeline, as a script
    └── selftest.sh                    vendor_boot round-trip self-test
```

## Development notes

- Patches to upstream sources belong in `tools/patch_orangefox_sources.py`: anchored on exact upstream text, idempotent, loud on failure (`--strict`), with selftest fixtures for apply/idempotency/missing-anchor/CRLF/partial cases. Run the selftest before committing.
- `verify_vendor_boot.py` is the contract for a flashable image — new device fixes should grow an invariant there (as done for the boot HAL impl, FastbootD wiring and VINTF fragment) rather than relying on on-device discovery.
- Persisted OrangeFox settings live in `/persist/Fox/.foxs` and override shipped defaults on every boot — when changing a persisted default, remember the candidate build only takes effect after those settings are reset/cleared on the device.
- The `fox_16.0` branch and the AOSP-16 manifest path are kept for reference only; do not merge work between the branches without re-validating the whole chain on-device.

## Troubleshooting

| Symptom | First thing to check |
|---|---|
| Android doesn't boot with OrangeFox flashed | PLATFORM fragment intact + `first_stage_ramdisk/fstab.mt8786` seeded (verifier checks both) |
| Recovery freezes on the Lenovo logo | `DT_NEEDED` closure in the verifier output; a trimmed lib (e.g. `libchrome.so`) is the classic cause |
| No ADB in recovery | MTP hijack: `/persist/Fox/.foxs` may carry `tw_mtp_enabled=1` — this build excludes MTP and downgrades `mtp,adb → adb`; clear the persisted setting if bound elsewhere |
| Taps register as drags | `TOUCH_RELEASE` missing in `/tmp/recovery.log` — the events.cpp guard patch must be applied (`patch: events.cpp release clobber ok` in CI log) |
| `fastboot devices` empty in FastbootD | `init.svc.boot-hal-1-2` must be `running` and `ffs.fastboot` bound; check `getprop sys.usb.state` → `fastboot` and the verifier's boot-HAL checks |
| `No such partition: system` on flash | Use the suffixed name (`system_a`) or a current build — slot resolution depends on the boot HAL being registered before fastbootd constructs |

## Disclaimer

Unofficial, work in progress, provided as-is. Flashing recovery images and modifying slot metadata can render a device unbootable if done carelessly — verify `current-slot`, keep the inactive slot and a stock image as fallback, and test on your own device at your own risk.
