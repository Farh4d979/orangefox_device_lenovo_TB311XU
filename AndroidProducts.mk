#
# Copyright (C) 2026 The OrangeFox Recovery Project
#
# SPDX-License-Identifier: GPL-3.0-only
#

PRODUCT_MAKEFILES := \
    $(LOCAL_DIR)/twrp_TB311XU.mk

# "twrp_TB311XU-bp2a-eng" is the Android 16 lunch spelling (release bp2a,
# variant eng). AOSP 12.1 parses a combo as "product-variant", so it reads that
# string as variant "bp2a" and refuses the whole choice list with
#   Invalid variant: bp2a
# which makes every "lunch twrp_TB311XU-*" fail. Keep only combos 12.1 accepts.
COMMON_LUNCH_CHOICES := \
    twrp_TB311XU-eng \
    twrp_TB311XU-userdebug \
    twrp_TB311XU-user
