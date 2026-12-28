"""Platform abstraction public exports."""

from mediaforge.infrastructure.platform.platform_ops import PlatformOps
from mediaforge.infrastructure.platform.single_instance import SingleInstanceGuard

__all__ = ["PlatformOps", "SingleInstanceGuard"]
