#
# Copyright (C) 2026 The OrangeFox Recovery Project
#
# SPDX-License-Identifier: GPL-3.0-only
#
# OrangeFox UI / behaviour settings for the Lenovo Tab K10 Gen 2.
#

# Panel is 1200x1920 (physical, native portrait) at 240 dpi ~ "hdpi", so the
# portrait_hdpi theme's 1080-unit wide canvas scales to 1728 units.  OF_SCREEN_H
# stays in the same *canvas* units as the theme it frames (a theme's
# splash/ui.xml is authored against it); it is NOT the panel's pixel height.
OF_SCREEN_H            := 1728
OF_STATUS_H            := 90
OF_STATUS_INDENT_LEFT  := 48
OF_STATUS_INDENT_RIGHT := 48
OF_HIDE_NOTCH          := 1
OF_CLOCK_POS           := 1
OF_USE_GREEN_LED       := 0

# Battery level is read from sysfs: the recovery ships no health HAL VINTF
# entry and no hwservicemanager, so GetBatteryInfo() would report a fake 100%.
# The mm8013 fuel gauge registers /sys/class/power_supply/battery.
OF_USE_LEGACY_BATTERY_SERVICES := 1

# Virtual A/B device: there is no /cache and both slots share vendor_boot.
# This one is an environment flag: vendorsetup.sh exports FOX_VIRTUAL_AB_DEVICE,
# and setting the old "OF_" spelling here is a hard build error in fox_12.1
#   error: "OF_VIRTUAL_AB_DEVICE" is obsolete. Use "export FOX_VIRTUAL_AB_DEVICE=1"

# Partition tools and dynamic partition helpers
OF_ENABLE_ALL_PARTITION_TOOLS := 1
OF_ENABLE_LPTOOLS             := 1

# Data handling: /sdcard lives on /data (FUSE), so unbind it before F2FS repair
# or format, and refresh /metadata afterwards so the ROM's vold generates a new
# metadata key for the fresh userdata.
OF_UNBIND_SDCARD_F2FS            := 1
OF_WIPE_METADATA_AFTER_DATAFORMAT := 1
OF_BIND_MOUNT_SDCARD_ON_FORMAT   := 1

# Quick backup: both boot images that a ROM update touches, and data
OF_QUICK_BACKUP_LIST := /boot;/vendor_boot;/data;

# The torch is driven through the MediaTek flashlight ioctl, not an LED class
# node the recovery could switch.
OF_FLASHLIGHT_ENABLE := 0

# LineageOS/AOSP based ROMs are Treble; skip the legacy compatibility check
OF_NO_TREBLE_COMPATIBILITY_CHECK := 1

# Reflashing OrangeFox from inside OrangeFox would copy the whole vendor_boot
# over the other slot, and with it the old ROM's PLATFORM ramdisk.
OF_NO_REFLASH_CURRENT_ORANGEFOX := 1

OF_OPTIONS_LIST_NUM    := 11
OF_USE_LZ4_COMPRESSION := 1
OF_SPLASH_MAX_SIZE     := 130

# Do not keep log history in Stable builds
ifeq ($(FOX_BUILD_TYPE),Stable)
    OF_DONT_KEEP_LOG_HISTORY := 1
endif
