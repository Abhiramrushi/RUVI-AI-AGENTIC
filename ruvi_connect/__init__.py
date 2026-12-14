"""Ruvi Connect subsystem.

This package adds the local gateway, device registry, pairing flow, and
protocol definitions used by Ruvi AI to reach companion devices.
"""

from .service import RuviConnectService, get_service

__all__ = ["RuviConnectService", "get_service"]
