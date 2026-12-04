# OrangeFox Recovery device tree - Lenovo Tab K10 Gen 2 (TB311XU)

Unofficial OrangeFox Recovery (fox_16.0, Android 16) device tree for the
Lenovo Tab K10 Gen 2, model TB311XU.

| | |
|---|---|
| SoC | MediaTek Helio G85 (MT6768), 4x Cortex-A75 + 4x Cortex-A55 |
| Kernel | GKI 6.6, boot header v4 |
| Firmware | Android 16, BP2A.250605.031.A3, build 37.529.261024W |
| Display | 10.1" 1200x1920 LCD, 240 dpi, backlight 0-4095 |
| Storage | Virtual A/B, dynamic partitions in an 11 GiB `super` |
| Dynamic group | `lenovo_dynamic_partitions` (11809062912 bytes) |
| Recovery | the RECOVERY ramdisk fragment (type 2) of a 64 MiB `vendor_boot` |

## Why the recovery is not an image of its own

This tablet has **no recovery partition**, and it does not boot the recovery
from `boot` either: `boot` carries only the GKI kernel (`ramdisk_size = 0`), and the
bootloader boots the recovery from a *vendor ramdisk fragment* inside
`vendor_boot`.

The stock 64 MiB `vendor_boot.img` is a header v4 image with two fragments:

| # | type | name | size compressed / cpio | contents |
|---|------|------|------------------------|----------|
| 0 | 1 PLATFORM | - | 7268003 / 26572140 | 172 kernel modules (`.ko`), MTK init scripts, `fstab.mt6768`, first-stage init |
| 1 | 2 RECOVERY | `recovery` | 17625272 / 37964032 | the stock recovery: `system/bin/recovery`, `fastbootd`, `minadbd` |

Both fragments are legacy LZ4 (`02214c18`). AOSP, when
`BOARD_INCLUDE_RECOVERY_RAMDISK_IN_VENDOR_BOOT := true` is set, emits a
`vendor_boot.img` that contains **only** the recovery ramdisk. Such an image never
boots on this device: first-stage init needs the PLATFORM fragment to load the
touch, charging and display modules.

So the build keeps the stock PLATFORM fragment, the stock DTB and the stock
bootconfig **byte for byte**, and replaces only the RECOVERY fragment:
`tools/vendor_boot_tool.py` parses the stock image, swaps that one fragment and
rebuilds the header, the ramdisk table and the AVB footer. The tool round-trips
the stock image byte for byte, which `tools/selftest.sh` proves.

## Layout

```
AndroidProducts.mk   product makefiles and lunch choices
BoardConfig.mk       platform, boot header v4, partitions, recovery flags
device.mk            base.mk, core_64_bit_only.mk, virtual_ab_ota/compression.mk
twrp_TB311XU.mk      the actual product
fox_TB311XU.mk       OrangeFox UI / behaviour settings
recovery.fstab       fs_mgr v2 format (EROFS + ext4 for every logical partition)
system.prop          recovery build props
vendorsetup.sh       FOX_* environment
recovery/root/       stock recovery rc files (init.recovery.mt6768.rc, ...)
prebuilt/dtb.img     stock DTB (147560 bytes)
prebuilt/dtb/dtb.dtb the same DTB, for BOARD_PREBUILT_DTBIMAGE_DIR
prebuilt/vendor_boot_stock.img  untouched stock vendor_boot (64 MiB), repack input
tools/vendor_boot_tool.py       unpack / extract / repack
tools/verify_vendor_boot.py     sanity checks of the repacked image
tools/build_vendor_boot.sh      build + repack + verify, run from the AOSP root
tools/selftest.sh               proves the repack pipeline before a long build
```

## Building

### GitHub Actions

The workflow in `.github/workflows/orangefox.yml` does the whole thing:

1. reclaims disk space, installs the AOSP build packages and a JDK 21
2. `repo init -u https://gitlab.com/OrangeFox/Manifest.git -b fox_16.0` + `repo sync`
3. clones this repository to `device/lenovo/TB311XU`
4. runs `tools/selftest.sh`
5. `lunch twrp_TB311XU-bp2a-eng && mka vendorbootimage`
6. repacks the ramdisk into the stock vendor_boot and verifies the result
7. uploads `vendor_boot_orangefox.img`, its sha256 and `FLASH.txt`

Trigger it with *Actions -> OrangeFox TB311XU -> Run workflow*. A first run
takes roughly 2-4 hours on a GitHub-hosted runner (sync plus build). The job is
capped at 350 minutes, so if the runner is too slow, use a self-hosted runner
with more CPU.

### Locally / on a build server

```bash
repo init -u https://gitlab.com/OrangeFox/Manifest.git -b fox_16.0
repo sync -c -j8 --force-sync --no-clone-bundle --no-tags
git clone <this repository> device/lenovo/TB311XU
bash device/lenovo/TB311XU/tools/build_vendor_boot.sh
```

## Flashing

Use the image from the workflow artifact. Both vendor_boot slots are flashed on
purpose: the ROM's OTA never rewrites `vendor_boot` on the other slot, so a stale
fragment there is harmless, and the recovery survives a slot switch.

```bash
fastboot flash vendor_boot_a vendor_boot_orangefox.img
fastboot flash vendor_boot_b vendor_boot_orangefox.img
fastboot reboot recovery
```

The image is not signed with Lenovo's key, like every other custom recovery, so
verification has to be disabled once:

```bash
fastboot --disable-verity --disable-verification flash vbmeta vbmeta.img
```

## Notes and known limitations

* **Data decryption** (`TW_INCLUDE_CRYPTO`, `TW_USE_FSCRYPT_POLICY := 2`) needs a
  working KeyMint / keystore2 stack. The stock PLATFORM fragment is preserved,
  so the ROM's own TEE services are present, but decryption is the one feature
  that cannot be verified without the hardware in hand. `/data` is f2fs with FBE
  policy v2 and `keydirectory=/metadata/vold/metadata_encryption`.
* **Backlight** is a 0-4095 LED class node
  (`/sys/class/leds/lcd-backlight/brightness`), default 2048.
* **No vibration motor**: `TW_NO_HAPTICS := true`.
* **Torch** is driven through the MediaTek flashlight ioctl, not an LED class
  node, so `OF_FLASHLIGHT_ENABLE := 0`.
* The tree ships **no kernel sources and no vendor blobs**. The recovery ramdisk
  is built from AOSP/OrangeFox sources; the device-specific kernel modules come
  from the stock PLATFORM fragment that the repack preserves.
* Reflashing OrangeFox from inside OrangeFox is disabled
  (`OF_NO_REFLASH_CURRENT_ORANGEFOX := 1`) because it would copy the whole
  vendor_boot, including the PLATFORM fragment of the ROM it was built for.
