"""Compatibility alias. Keep a single module for calendar caches and callers."""
import sys
from ..domain import simulation

sys.modules[__name__] = simulation
