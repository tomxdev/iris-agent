"""
Base provider interfaces.
All providers implement these abstract classes.
"""

from abc import ABC, abstractmethod
from typing import Dict, List, Optional


class BaseMetricsProvider(ABC):
    """Interface for metrics providers (Datadog, Prometheus, etc.)."""
    
    @abstractmethod
    def query_metrics(
        self, 
        service: str, 
        metric: str, 
        period_minutes: int = 60
    ) -> Dict:
        """
        Queries metrics for a service.
        
        Args:
            service: Service name
            metric: Metric type (latency, throughput, error_rate, cpu, memory)
            period_minutes: Time window
            
        Returns:
            Dict with metric data
        """
        pass
    
    @abstractmethod
    def check_cluster_resources(
        self, 
        cluster: str, 
        namespace: Optional[str] = None
    ) -> Dict:
        """
        Checks cluster resource utilization.
        
        Args:
            cluster: Cluster name
            namespace: Optional namespace filter
            
        Returns:
            Dict with cluster resources
        """
        pass


class BaseLogsProvider(ABC):
    """Interface for logs providers (Datadog, Elasticsearch, Loki, etc.)."""
    
    @abstractmethod
    def get_error_logs(
        self, 
        service: str, 
        period_minutes: int = 30, 
        level: str = "error"
    ) -> Dict:
        """
        Gets error logs from a service.
        
        Args:
            service: Service name
            period_minutes: Time window
            level: Minimum log level
            
        Returns:
            Dict with grouped errors
        """
        pass
    
    @abstractmethod
    def check_partner_status(self, partner_id: int) -> Dict:
        """
        Checks partner integration status.
        
        Args:
            partner_id: Partner ID
            
        Returns:
            Dict with partner status and metrics
        """
        pass


class BaseDeployProvider(ABC):
    """Interface for deploy providers (ArgoCD, GitHub, GitLab, etc.)."""
    
    @abstractmethod
    def get_recent_deploys(
        self, 
        service: str, 
        hours_window: int = 4
    ) -> Dict:
        """
        Gets recent deploys for a service.
        
        Args:
            service: Service name
            hours_window: Time window in hours
            
        Returns:
            Dict with deploy list
        """
        pass
    
    @abstractmethod
    def get_commit_details(
        self, 
        version: str, 
        service: str = ""
    ) -> Dict:
        """
        Gets commit/changeset details.
        
        Args:
            version: Version or commit hash
            service: Service name
            
        Returns:
            Dict with commit details
        """
        pass
