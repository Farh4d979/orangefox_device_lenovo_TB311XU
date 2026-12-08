#
# Copyright (C) 2026 The OrangeFox Recovery Project
#
# SPDX-License-Identifier: GPL-3.0-only
#

DEVICE_PATH := device/lenovo/TB311XU

# Base product: 64-bit only recovery (every vendor blob is arm64)
$(call inherit-product, $(SRC_TARGET_DIR)/product/base.mk)
# core_64_bit_only.mk only exists from Android 13 on. fox_12.1 is AOSP 12.1,
# where the file is absent, so guard it: a plain inherit-product of a missing
# makefile is a hard build error ("Cannot find product makefile").
$(call inherit-product-if-exists, $(SRC_TARGET_DIR)/product/core_64_bit_only.mk)

# Virtual A/B with compression. Besides the ro.virtual_ab.* properties this
# places snapuserd and its dependencies in the vendor ramdisk, which
# first-stage init needs in order to boot a ROM from a snapshot.
$(call inherit-product, $(SRC_TARGET_DIR)/product/virtual_ab_ota/compression.mk)

# Project quotas and casefolding, matching what the ROM's vold expects
$(call inherit-product, $(SRC_TARGET_DIR)/product/emulated_storage.mk)

# Dynamic partitions
PRODUCT_USE_DYNAMIC_PARTITIONS := true
PRODUCT_BUILD_SUPER_PARTITION := false

# This tree ships no kernel sources
PRODUCT_OTA_ENFORCE_VINTF_KERNEL_REQUIREMENTS := false

# Recovery common configuration
$(call inherit-product, vendor/twrp/config/common.mk)

# OrangeFox settings
$(call inherit-product-if-exists, $(DEVICE_PATH)/fox_TB311XU.mk)

PRODUCT_SOONG_NAMESPACES += $(DEVICE_PATH)
