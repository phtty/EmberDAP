# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""Built-in option-byte adapters."""

from .at32f455 import At32F455OptionAdapter
from .gd32h7 import Gd32H7OptionAdapter
from .generic import GenericMemoryOptionAdapter, GenericRegisterOptionAdapter
from .stm32f4 import Stm32F4OptionAdapter
from .stm32h7 import Stm32H7OptionAdapter

__all__ = [
    "At32F455OptionAdapter",
    "Gd32H7OptionAdapter",
    "GenericMemoryOptionAdapter",
    "GenericRegisterOptionAdapter",
    "Stm32F4OptionAdapter",
    "Stm32H7OptionAdapter",
]
