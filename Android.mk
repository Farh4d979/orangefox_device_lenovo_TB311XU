#
# Copyright (C) 2026 The OrangeFox Recovery Project
#
# SPDX-License-Identifier: GPL-3.0-only
#

LOCAL_PATH := $(call my-dir)

ifeq ($(TARGET_DEVICE),TB311XU)
include $(call all-subdir-makefiles,$(LOCAL_PATH))
endif
