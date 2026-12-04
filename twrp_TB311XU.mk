#
# Copyright (C) 2026 The OrangeFox Recovery Project
#
# SPDX-License-Identifier: GPL-3.0-only
#

DEVICE_PATH := device/lenovo/TB311XU

# Inherit from the device configuration
$(call inherit-product, $(DEVICE_PATH)/device.mk)

PRODUCT_RELEASE_NAME := TB311XU

PRODUCT_DEVICE       := TB311XU
PRODUCT_NAME         := twrp_TB311XU
PRODUCT_BRAND        := Lenovo
PRODUCT_MODEL        := TB311XU
PRODUCT_MANUFACTURER := LENOVO

# Assert
TARGET_OTA_ASSERT_DEVICE := TB311XU,tb8786p1_64_k66,mt6768
