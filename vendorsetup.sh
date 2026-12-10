#
# Copyright (C) 2026 The OrangeFox Recovery Project
#
# SPDX-License-Identifier: GPL-3.0-only
#

FDEVICE="TB311XU"

fox_get_target_device() {
	export script_path="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
	if echo "$script_path" | grep -q "$FDEVICE"; then
		FOX_BUILD_DEVICE="$FDEVICE"
	elif echo "$0" | grep -q "$FDEVICE"; then
		FOX_BUILD_DEVICE="$FDEVICE"
	fi
}

if [ -z "$FOX_BUILD_DEVICE" ]; then
	fox_get_target_device
fi

if [ "$FOX_BUILD_DEVICE" = "$FDEVICE" ]; then
	echo "Detected build device: $FOX_BUILD_DEVICE"

	# Virtual A/B: the recovery is a vendor_boot ramdisk fragment
	export FOX_VIRTUAL_AB_DEVICE=1
	export FOX_RECOVERY_SYSTEM_PARTITION="/dev/block/mapper/system"
	export FOX_RECOVERY_VENDOR_PARTITION="/dev/block/mapper/vendor"

	# Utilities shipped in the ramdisk.
	#
	# The recovery lives in the fixed 64 MiB vendor_boot partition, where the
	# stock image already uses 25 MB and OrangeFox alone builds ~99 MiB of cpio.
	# Every binary here is ~1-2 MB, and the cpio has to fit the slot: keep only
	# the archive/compression tools that the Fox addons shell out to.
	export FOX_USE_TAR_BINARY=1
	export FOX_USE_LZ4_BINARY=1
	export FOX_USE_SED_BINARY=1
	export FOX_USE_XZ_UTILS=1
	export FOX_USE_ZSTD_BINARY=1
	export FOX_USE_BUSYBOX_BINARY=1
	export FOX_DELETE_AROMAFM=1
	export FOX_ENABLE_APP_MANAGER=1

	# Dropped: the KernelSU/Magisk zips are 11 MiB + 2 MiB of the ramdisk and
	# only matter for the *booted* Android, plus a 3 MiB ksud binary, while the
	# Magisk/SUKisu profile scripts stay included and keep working.
	export FOX_MOVE_MAGISK_INSTALLER_TO_RAMDISK=0
	export FOX_ENABLE_KERNELSU_SUPPORT=0
	export FOX_ENABLE_KERNELSU_NEXT_SUPPORT=0
	export FOX_ENABLE_SUKISU_SUPPORT=0

	# Fox settings
	export FOX_VARIANT="crypto"
	export FOX_BUILD_TYPE="Beta"
	export FOX_SETTINGS_ROOT_DIRECTORY="/persist"
	export FOX_ALLOW_EARLY_SETTINGS_LOAD=1
	export FOX_RESET_SETTINGS="disabled"
else
	echo "I: vendorsetup.sh skipped; device mismatch or environment issue."
fi
