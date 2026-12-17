#
# Copyright (C) 2026 The OrangeFox Recovery Project
#
# SPDX-License-Identifier: GPL-3.0-only
#
# Lenovo Tab K10 Gen 2 (TB311XU)
#   SoC      : MediaTek Helio G85 (MT6768), 4x Cortex-A75 + 4x Cortex-A55
#   Kernel   : GKI 6.6, boot header v4
#   Storage  : Virtual A/B, dynamic partitions in an 11 GiB "super"
#   Recovery : NOT a partition. It is the RECOVERY fragment (type 2) of the
#              64 MiB vendor_boot.img; boot.img carries only the GKI kernel.
#
# Every size and address below was read from the running device
# (/proc/partitions, lpdump, the unpacked stock vendor_boot.img).
#

DEVICE_PATH := device/lenovo/TB311XU

# ---------------------------------------------------------------------------
# Architecture
# ---------------------------------------------------------------------------
TARGET_ARCH                := arm64
TARGET_ARCH_VARIANT        := armv8-2a
TARGET_CPU_ABI             := arm64-v8a
TARGET_CPU_ABI2            :=
TARGET_CPU_VARIANT         := generic
TARGET_CPU_VARIANT_RUNTIME := cortex-a75

TARGET_2ND_ARCH                := arm
TARGET_2ND_ARCH_VARIANT        := armv8-2a
TARGET_2ND_CPU_ABI             := armeabi-v7a
TARGET_2ND_CPU_ABI2            := armeabi
TARGET_2ND_CPU_VARIANT         := generic
TARGET_2ND_CPU_VARIANT_RUNTIME := cortex-a55

ENABLE_CPUSETS   := true
ENABLE_SCHEDBOOST := true

TARGET_USES_64_BIT_BINDER   := true
TARGET_SUPPORTS_64_BIT_APPS := true
TARGET_SUPPORTS_32_BIT_APPS := true
TARGET_IS_64_BIT            := true

# ---------------------------------------------------------------------------
# Platform
# ---------------------------------------------------------------------------
TARGET_BOARD_PLATFORM        := mt6768
TARGET_BOOTLOADER_BOARD_NAME := tb8786p1_64_k66
TARGET_NO_BOOTLOADER         := true

# ---------------------------------------------------------------------------
# Kernel / boot images
#
# The GKI kernel lives in boot.img and is never rebuilt here: only vendor_boot
# is produced.  The addresses are those of the stock vendor_boot:
#   kernel 0x40080000, ramdisk 0x47c80000, tags/dtb 0x4bc80000
# ---------------------------------------------------------------------------
TARGET_NO_KERNEL                := true
BOARD_USES_GENERIC_KERNEL_IMAGE := true

BOARD_KERNEL_BASE        := 0x40000000
BOARD_KERNEL_PAGESIZE    := 4096
BOARD_KERNEL_OFFSET      := 0x00008000
BOARD_RAMDISK_OFFSET     := 0x07c80000
BOARD_KERNEL_TAGS_OFFSET := 0x0bc80000
BOARD_DTB_OFFSET         := 0x0bc80000

BOARD_BOOT_HEADER_VERSION        := 4
BOARD_VENDOR_BOOT_HEADER_VERSION := 4
BOARD_KERNEL_CMDLINE := bootopt=64S3,32N2,64N2 loglevel=8

TARGET_PREBUILT_DTB          := $(DEVICE_PATH)/prebuilt/dtb.img
BOARD_PREBUILT_DTBIMAGE_DIR  := $(DEVICE_PATH)/prebuilt/dtb
BOARD_INCLUDE_DTB_IN_BOOTIMG := true

BOARD_MKBOOTIMG_ARGS := --header_version $(BOARD_BOOT_HEADER_VERSION) \
    --kernel_offset $(BOARD_KERNEL_OFFSET) \
    --ramdisk_offset $(BOARD_RAMDISK_OFFSET) \
    --tags_offset $(BOARD_KERNEL_TAGS_OFFSET) \
    --dtb_offset $(BOARD_DTB_OFFSET) \
    --dtb $(TARGET_PREBUILT_DTB)

# The stock vendor_boot ramdisk fragments are legacy LZ4 compressed
BOARD_RAMDISK_USE_LZ4 := true

# ---------------------------------------------------------------------------
# Recovery in vendor_boot
# ---------------------------------------------------------------------------
BOARD_VENDOR_BOOTIMAGE_PARTITION_SIZE         := 67108864
# Both flags are mandatory together in Android 16 (board_config.mk:1069):
# MOVE_* puts recovery resources into the vendor_boot ramdisk fragment,
# INCLUDE_* folds that fragment into vendor_boot.img.
BOARD_MOVE_RECOVERY_RESOURCES_TO_VENDOR_BOOT  := true
BOARD_INCLUDE_RECOVERY_RAMDISK_IN_VENDOR_BOOT := true

# ---------------------------------------------------------------------------
# Partitions
# ---------------------------------------------------------------------------
BOARD_FLASH_BLOCK_SIZE               := 262144
BOARD_BOOTIMAGE_PARTITION_SIZE       := 33554432
BOARD_INIT_BOOT_IMAGE_PARTITION_SIZE := 8388608
BOARD_DTBOIMG_PARTITION_SIZE         := 8388608
BOARD_USES_METADATA_PARTITION        := true
BOARD_HAS_LARGE_FILESYSTEM           := true

# Virtual A/B (super is 11 GiB, the group is 2 MiB smaller)
BOARD_SUPER_PARTITION_SIZE           := 11811160064
BOARD_SUPER_PARTITION_GROUPS         := lenovo_dynamic_partitions
BOARD_LENOVO_DYNAMIC_PARTITIONS_SIZE := 11809062912
# system_dlkm is an Android 13+ logical partition. AOSP 12.1 has no such
# partition and rejects it outright while parsing the board:
#   BOARD_LENOVO_DYNAMIC_PARTITIONS_PARTITION_LIST contains invalid
#   partition name system_dlkm
BOARD_LENOVO_DYNAMIC_PARTITIONS_PARTITION_LIST := \
    system \
    system_ext \
    product \
    vendor \
    vendor_dlkm \
    odm_dlkm

AB_OTA_UPDATER := true
AB_OTA_PARTITIONS += \
    boot \
    init_boot \
    vendor_boot \
    dtbo \
    vbmeta \
    vbmeta_system \
    vbmeta_vendor \
    odm_dlkm \
    product \
    system \
    system_ext \
    vendor \
    vendor_dlkm

# ---------------------------------------------------------------------------
# File systems (the logical partitions are EROFS; only userdata is F2FS)
# ---------------------------------------------------------------------------
TARGET_USERIMAGES_USE_EXT4  := true
TARGET_USERIMAGES_USE_F2FS  := true
TARGET_USERIMAGES_USE_EROFS := true

BOARD_SYSTEMIMAGE_FILE_SYSTEM_TYPE       := erofs
BOARD_SYSTEM_EXTIMAGE_FILE_SYSTEM_TYPE   := erofs
BOARD_PRODUCTIMAGE_FILE_SYSTEM_TYPE      := erofs
BOARD_VENDORIMAGE_FILE_SYSTEM_TYPE       := erofs
BOARD_SYSTEM_DLKMIMAGE_FILE_SYSTEM_TYPE  := erofs
BOARD_VENDOR_DLKMIMAGE_FILE_SYSTEM_TYPE  := erofs
BOARD_ODM_DLKMIMAGE_FILE_SYSTEM_TYPE     := erofs
BOARD_USERDATAIMAGE_FILE_SYSTEM_TYPE     := f2fs

# No ODM partition on this device: odm_dlkm exists, odm does not, so
# TARGET_COPY_OUT_ODM must stay at its default (otherwise board_config.mk
# demands BOARD_PREBUILT_ODMIMAGE or BOARD_ODMIMAGE_FILE_SYSTEM_TYPE).
TARGET_COPY_OUT_VENDOR      := vendor
TARGET_COPY_OUT_PRODUCT     := product
TARGET_COPY_OUT_SYSTEM_EXT  := system_ext
TARGET_COPY_OUT_SYSTEM_DLKM := system_dlkm
TARGET_COPY_OUT_VENDOR_DLKM := vendor_dlkm
TARGET_COPY_OUT_ODM_DLKM    := odm_dlkm

# ---------------------------------------------------------------------------
# Recovery / TWRP
# ---------------------------------------------------------------------------
TARGET_RECOVERY_FSTAB    := $(DEVICE_PATH)/recovery.fstab
TW_SKIP_ADDITIONAL_FSTAB := true
RECOVERY_SDCARD_ON_DATA  := true

# Display: 10.1" panel, 240 dpi, backlight 0-4095.
#
# The panel and the digitizer are native PORTRAIT 1200x1920 (himax-touchscreen
# reports ABS_MT X 0..11999 / Y 0..19199, i.e. portrait axes).  Android's
# "Physical size: 1200x1920 ... logicalFrame 1920x1200" only looks landscape
# because SurfaceFlinger applies its own orientation offset
# (ro.surface_flinger.primary_display_orientation); nothing like that runs in
# recovery, so minui sees the raw 1200x1920 fbdev.  Hence a portrait theme, a
# 1200 pixel wide canvas and a 1920 pixel high framebuffer:
#   TW_THEME (portrait_hdpi) + TW_ROTATION (0, portrait) + OF_SCREEN_H (1728 =
#   1920 * 1080 / 1200 canvas height).
TW_THEME                := portrait_hdpi
TW_ROTATION             := 0
TW_FRAMERATE            := 60
TW_SCREEN_BLANK_ON_BOOT := true
# MediaTek DRM exposes the panel as XBGR8888, which TWRP wants as RGBX_8888;
# the default BGRA_8888 would swap red and blue.
TARGET_RECOVERY_PIXEL_FORMAT := RGBX_8888
TW_BRIGHTNESS_PATH      := "/sys/class/leds/lcd-backlight/brightness"
# The backlight sysfs node takes 0-4095, not the 0-255 TWRP assumes: writing 255
# there (the old value) leaves the panel at 6% and the whole UI unreadable.
# Settings are persisted in /persist/Fox/.foxs, so a stale value survives a
# reflash; TW_MAX_BRIGHTNESS must match the hardware scale for it to be sane.
TW_MAX_BRIGHTNESS       := 4095
TW_DEFAULT_BRIGHTNESS   := 2048

# Input devices, read from the running tablet (/proc/bus/input/devices):
#   event0 mtk-pmic-keys      KEY_POWER / KEY_VOLUMEDOWN
#   event1 mtk-kpd            KEY_VOLUMEUP
#   event2 himax-touchscreen  the only absolute-position device:
#                             EV_ABS, INPUT_PROP_DIRECT, MT protocol B,
#                             ABS_MT_POSITION_X 0..11999, _Y 0..19199,
#                             TOUCH_MAJOR/WIDTH_MAJOR/PRESSURE 0..200,
#                             TRACKING_ID 0..65535
#   event3 hall-switch-input  KEY_NAV_INFO / KEY_BRIGHTNESS_MENU + SW_LID
#   event4-7 aw_sar0_ch0d/1d/3d/4d        EV_KEY only, no EV_ABS
# A lift from event2 is a Protocol B packet: ABS_MT_TRACKING_ID ffffffff,
# TOUCH_MAJOR 0, WIDTH_MAJOR 0, PRESSURE 0, BTN_TOUCH UP, then SYN_REPORT,
# and it carries no ABS_MT_POSITION_X/Y. The TOUCH_MAJOR 0 and PRESSURE 0
# assignments downgraded the release flag that TRACKING_ID -1 had just set,
# so the lift never reached the GUI and a tap arrived as an endless
# TOUCH_HOLD/TOUCH_REPEAT. tools/patch_orangefox_sources.py guards both
# assignments against that. Nothing is blacklisted: no second
# absolute-position device exists, so this has to be fixed in minuitwrp.
# TW_EVENT_LOGGING is DISABLED. It used to set the tw_event_logging Soong
# flag, which vendor/twrp/build/soong/Android.bp (module type "twrp", the
# "twrp_defaults" that minuitwrp/Android.bp and gui/Android.bp inherit) turns
# into -D_EVENT_LOGGING. minuitwrp/events.cpp and gui/gui.cpp only ever test
# #ifdef _EVENT_LOGGING, and events.cpp has its own copy of that define
# commented out at the top, so the flag has to come from the build system.
# It was turned on for one build only, to prove the touch fix above: that
# build logged E:TOUCH_RELEASE for every lift, and touch now works. Its cost
# is not free - it prints one line per input event, so a few minutes of
# tapping produced a 1 MB /tmp/recovery.log, which is a tmpfs backed by RAM.
# Set it back to true, on its own line, if a future input bug needs the raw
# event stream again.
TW_EVENT_LOGGING := false

# FBE + metadata encryption (fscrypt policy v2, keydirectory on /metadata)
TW_INCLUDE_CRYPTO               := true
TW_INCLUDE_CRYPTO_FBE           := true
TW_INCLUDE_FBE_METADATA_DECRYPT := true
TW_USE_FSCRYPT_POLICY           := 2

# Tools
TW_INCLUDE_FASTBOOTD    := true
TW_INCLUDE_REPACKTOOLS  := true
TW_INCLUDE_RESETPROP    := true
TW_INCLUDE_LIBRESETPROP := true
TW_INCLUDE_LPDUMP       := true
TW_INCLUDE_LPTOOLS      := true
TW_INCLUDE_NTFS_3G      := true
TW_INCLUDE_FUSE_EXFAT   := true
TW_INCLUDE_FUSE_NTFS    := true
# toybox installs grep/awk/zip/terminfo as 0.1-0.6 MB statics the recovery never
# calls; busybox (FOX_USE_BUSYBOX_BINARY) already provides all of them and the
# recovery ramdisk has to stay inside the fixed vendor_boot partition.
# NOTE: several Fox scripts call "toybox ..." explicitly, so this only stays
# safe while busybox's applets cover them.
TW_USE_TOOLBOX          := false
TW_EXCLUDE_TWRPAPP      := true
TW_EXCLUDE_APEX         := true
TW_HAS_EDL_MODE         := true

TWRP_INCLUDE_LOGCAT := true
TARGET_USES_LOGD    := true
# The full translation set is several MiB of the vendor_boot ramdisk and the UI
# is only used in English on this device.
TW_EXTRA_LANGUAGES  := false
TW_DEFAULT_LANGUAGE := en
TW_DEVICE_VERSION   := TB311XU-1
TW_USE_SERIALNO_PROPERTY_FOR_DEVICE_ID := true

# No vibration motor on this tablet
TW_NO_HAPTICS := true

# ---------------------------------------------------------------------------
# Properties
# ---------------------------------------------------------------------------
# The OrangeFox ramdisk carries no /system/build.prop, so every ro.* property
# the recovery init or adbd reads has to be baked in here.
#
#  - ro.hardware must match the compiled init.recovery.<x>.rc file name,
#    otherwise no recovery rc is imported at all. It is mt8786, the value the
#    bootloader passes and the one read back from the running recovery
#    (run 26 getprop: ro.hardware=mt8786), so the file is
#    recovery/root/init.recovery.mt8786.rc.
#  - ro.debuggable=1 is what bootable/recovery's init.rc waits for before it
#    starts adbd; the stock ROM is a user build (ro.debuggable=0) and that
#    condition silently never fires.
#  - ro.adb.secure=0 accepts every host key without a first-time prompt.
#    Recovery is not reachable over the network, and the authorized keys live in
#    /data/misc/adb, which is encrypted until the user enters a password.
ADDITIONAL_DEFAULT_PROPERTIES += \
    ro.hardware=mt8786 \
    ro.debuggable=1 \
    ro.adb.secure=0 \
    persist.sys.usb.config=adb

# ---------------------------------------------------------------------------
# USB (recovery/root/init.recovery.usb.rc owns the configfs gadget)
# ---------------------------------------------------------------------------
# TWRP's stock init.recovery.usb.rc drives the legacy /sys/class/android_usb
# interface, which this kernel does not have; our file of the same name
# replaces it.
TW_EXCLUDE_DEFAULT_USB_INIT := true
# ../persist/Fox/.foxs on the tablet has tw_mtp_enabled=1, and Enable_MTP() sets
# sys.usb.config=mtp,adb while writing legacy android_usb nodes. With no MTP
# function in the gadget that left musb-hdrc unbound and the port dead, so MTP
# stays out of this bring-up build.
TW_EXCLUDE_MTP := true

# ---------------------------------------------------------------------------
# Recovery init imports
# ---------------------------------------------------------------------------
# Two init.rc files run in parallel and both own the configfs gadget:
#  - /system/etc/init/hw/init.rc (bootable/recovery etc/init.rc): creates g1
#    when sys.usb.configfs=1, and binds 0xD001 in "sys.usb.config=adb &&
#    sys.usb.ffs.ready=1 && sys.usb.configfs=1";
#  - /init.recovery.usb.rc (recovery/root/, always imported on line 4 of the
#    former): creates the Lenovo g1 and binds 0x17EF/0x7EF1.
# Both "on fs ... configfs=1" actions would run in dump order, and the second
# one dies on "mkdir" of the existing /config/usb_gadget/g1. The first one to
# run defines the gadget, so the stock /system/etc/init/hw/init.rc is dropped
# from the ramdisk and the TWRP one is installed under that exact path by
# tools/inject_init_rc.py (which also refuses bootconfig init_rc overrides).
TARGET_SYSTEM_ROOT_RECOVERY_INIT_RC_EXCLUDE := true

# ---------------------------------------------------------------------------
# Build environment
# ---------------------------------------------------------------------------
ALLOW_MISSING_DEPENDENCIES := true
BUILD_BROKEN_ELF_PREBUILT_PRODUCT_COPY_FILES := true
LC_ALL := C

PLATFORM_VERSION             := 99.87.36
PLATFORM_VERSION_LAST_STABLE := $(PLATFORM_VERSION)
PLATFORM_SECURITY_PATCH      := 2099-12-31
VENDOR_SECURITY_PATCH        := $(PLATFORM_SECURITY_PATCH)
# The device really ships API 34, but this build is AOSP 12.1 (SDK 32) and
# gen_build_prop rejects an image that claims to be newer than the framework
# it was built from:
#   error: ro.board.first_api_level(34) must be less than or equal to
#          ro.build.version.sdk(32)
# Nothing in recovery reads this property; keep the build self-consistent.
BOARD_SHIPPING_API_LEVEL     := 32

# The stock vbmeta chain cannot be reproduced (no Lenovo private key), so the
# repack keeps the stock (now stale) chained vbmeta footer as-is: the device
# must be flashed with verification disabled. See tools/vendor_boot_tool.py.
BOARD_AVB_ENABLE := false
