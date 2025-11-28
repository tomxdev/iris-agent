"""
Data providers for production integrations.
Each provider implements a common interface and uses integrations_config.
"""

from providers.base_provider import BaseMetricsProvider, BaseLogsProvider, BaseDeployProvider
from providers.metrics_provider import get_metrics_provider
from providers.logs_provider import get_logs_provider
from providers.deploy_provider import get_deploy_provider

__all__ = [
    "BaseMetricsProvider",
    "BaseLogsProvider", 
    "BaseDeployProvider",
    "get_metrics_provider",
    "get_logs_provider",
    "get_deploy_provider"
]
