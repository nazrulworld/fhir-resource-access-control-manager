"""SMART discovery: the ``.well-known/smart-configuration`` document and its routes."""

from fracm.discovery.document import build_smart_configuration
from fracm.discovery.router import WELL_KNOWN_PATH, discovery_router

__all__ = ["WELL_KNOWN_PATH", "build_smart_configuration", "discovery_router"]
