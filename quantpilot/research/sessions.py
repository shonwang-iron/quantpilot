"""Compatibility alias. Keep a single module for calendar caches and callers."""
import sys
from ..domain import sessions

sys.modules[__name__] = sessions
