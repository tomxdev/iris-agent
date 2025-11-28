"""
Metrics providers implementations.
Supports Datadog, Prometheus, and Mock.
"""

import requests
from datetime import datetime, timedelta
from typing import Dict, Optional

from providers.base_provider import BaseMetricsProvider
from integrations_config import integrations


class DatadogMetricsProvider(BaseMetricsProvider):
    """Datadog metrics provider implementation."""
    
    def __init__(self):
        self.config = integrations.datadog
        self.base_url = f"https://api.{self.config.site}"
        self.headers = {
            "DD-API-KEY": self.config.api_key,
            "DD-APPLICATION-KEY": self.config.app_key,
            "Content-Type": "application/json"
        }
    
    def query_metrics(
        self, 
        service: str, 
        metric: str, 
        period_minutes: int = 60
    ) -> Dict:
        """Queries metrics from Datadog."""
        
        now = int(datetime.now().timestamp())
        start = now - (period_minutes * 60)
        
        # Map metric types to Datadog queries
        metric_queries = {
            "latency": f"avg:trace.http.request.duration{{service:{service}}}",
            "throughput": f"sum:trace.http.request.hits{{service:{service}}}.as_rate()",
            "error_rate": f"sum:trace.http.request.errors{{service:{service}}}.as_rate()",
            "cpu": f"avg:kubernetes.cpu.usage.total{{kube_deployment:{service}}}",
            "memory": f"avg:kubernetes.memory.usage{{kube_deployment:{service}}}"
        }
        
        query = metric_queries.get(metric, metric_queries["latency"])
        
        try:
            response = requests.get(
                f"{self.base_url}/api/v1/query",
                headers=self.headers,
                params={
                    "from": start,
                    "to": now,
                    "query": query
                },
                timeout=30
            )
            response.raise_for_status()
            data = response.json()
            
            return {
                "service": service,
                "metric": metric,
                "period_minutes": period_minutes,
                "timestamp": datetime.now().isoformat(),
                "source": "datadog",
                "data": self._parse_datadog_response(data, metric)
            }
            
        except Exception as e:
            return {
                "service": service,
                "metric": metric,
                "error": str(e),
                "source": "datadog"
            }
    
    def _parse_datadog_response(self, data: Dict, metric: str) -> Dict:
        """Parses Datadog API response into standard format."""
        series = data.get("series", [])
        if not series:
            return {}
        
        points = series[0].get("pointlist", [])
        if not points:
            return {}
        
        values = [p[1] for p in points if p[1] is not None]
        if not values:
            return {}
        
        current = values[-1]
        baseline = sum(values) / len(values)
        
        return {
            "current": current,
            "baseline": baseline,
            "trend": "rising" if current > baseline else "falling",
            "anomaly": abs(current - baseline) / baseline > 0.2 if baseline else False
        }
    
    def check_cluster_resources(
        self, 
        cluster: str, 
        namespace: Optional[str] = None
    ) -> Dict:
        """Checks cluster resources via Datadog."""
        
        now = int(datetime.now().timestamp())
        start = now - 300  # Last 5 minutes
        
        ns_filter = f",kube_namespace:{namespace}" if namespace else ""
        
        queries = {
            "cpu": f"avg:kubernetes.cpu.usage.total{{kube_cluster_name:{cluster}{ns_filter}}}",
            "memory": f"avg:kubernetes.memory.usage{{kube_cluster_name:{cluster}{ns_filter}}}",
            "pods_running": f"sum:kubernetes.pods.running{{kube_cluster_name:{cluster}{ns_filter}}}"
        }
        
        results = {}
        for name, query in queries.items():
            try:
                response = requests.get(
                    f"{self.base_url}/api/v1/query",
                    headers=self.headers,
                    params={"from": start, "to": now, "query": query},
                    timeout=30
                )
                response.raise_for_status()
                data = response.json()
                series = data.get("series", [])
                if series and series[0].get("pointlist"):
                    results[name] = series[0]["pointlist"][-1][1]
            except Exception:
                results[name] = None
        
        return {
            "cluster": cluster,
            "namespace": namespace,
            "timestamp": datetime.now().isoformat(),
            "source": "datadog",
            "resources": results
        }


class PrometheusMetricsProvider(BaseMetricsProvider):
    """Prometheus metrics provider implementation."""
    
    def __init__(self):
        self.config = integrations.prometheus
        self.base_url = self.config.url
    
    def query_metrics(
        self, 
        service: str, 
        metric: str, 
        period_minutes: int = 60
    ) -> Dict:
        """Queries metrics from Prometheus."""
        
        # Map metric types to PromQL queries
        metric_queries = {
            "latency": f'histogram_quantile(0.99, rate(http_request_duration_seconds_bucket{{service="{service}"}}[5m]))',
            "throughput": f'rate(http_requests_total{{service="{service}"}}[5m])',
            "error_rate": f'rate(http_requests_total{{service="{service}",status=~"5.."}}[5m])',
            "cpu": f'rate(container_cpu_usage_seconds_total{{pod=~"{service}.*"}}[5m])',
            "memory": f'container_memory_usage_bytes{{pod=~"{service}.*"}}'
        }
        
        query = metric_queries.get(metric, metric_queries["latency"])
        
        try:
            response = requests.get(
                f"{self.base_url}/api/v1/query",
                params={"query": query},
                timeout=30
            )
            response.raise_for_status()
            data = response.json()
            
            return {
                "service": service,
                "metric": metric,
                "period_minutes": period_minutes,
                "timestamp": datetime.now().isoformat(),
                "source": "prometheus",
                "data": self._parse_prometheus_response(data)
            }
            
        except Exception as e:
            return {
                "service": service,
                "metric": metric,
                "error": str(e),
                "source": "prometheus"
            }
    
    def _parse_prometheus_response(self, data: Dict) -> Dict:
        """Parses Prometheus API response into standard format."""
        results = data.get("data", {}).get("result", [])
        if not results:
            return {}
        
        value = float(results[0].get("value", [0, 0])[1])
        
        return {
            "current": value,
            "baseline": value,  # Would need historical query for real baseline
            "trend": "stable",
            "anomaly": False
        }
    
    def check_cluster_resources(
        self, 
        cluster: str, 
        namespace: Optional[str] = None
    ) -> Dict:
        """Checks cluster resources via Prometheus."""
        
        ns_filter = f',namespace="{namespace}"' if namespace else ""
        
        queries = {
            "cpu": f'sum(rate(container_cpu_usage_seconds_total{{cluster="{cluster}"{ns_filter}}}[5m]))',
            "memory": f'sum(container_memory_usage_bytes{{cluster="{cluster}"{ns_filter}}})',
            "pods_running": f'count(kube_pod_status_phase{{cluster="{cluster}"{ns_filter},phase="Running"}})'
        }
        
        results = {}
        for name, query in queries.items():
            try:
                response = requests.get(
                    f"{self.base_url}/api/v1/query",
                    params={"query": query},
                    timeout=30
                )
                response.raise_for_status()
                data = response.json()
                result = data.get("data", {}).get("result", [])
                if result:
                    results[name] = float(result[0].get("value", [0, 0])[1])
            except Exception:
                results[name] = None
        
        return {
            "cluster": cluster,
            "namespace": namespace,
            "timestamp": datetime.now().isoformat(),
            "source": "prometheus",
            "resources": results
        }


class MockMetricsProvider(BaseMetricsProvider):
    """Mock metrics provider for demo mode."""
    
    MOCK_METRICS = {
        "latency": {
            "unit": "ms",
            "current": {"p50": 450, "p95": 890, "p99": 1250},
            "baseline": {"p50": 120, "p95": 280, "p99": 450},
            "trend": "rising",
            "anomaly": True
        },
        "throughput": {
            "unit": "req/min",
            "current": 523,
            "baseline": 890,
            "variation_percent": -41.2,
            "trend": "falling",
            "anomaly": True
        },
        "error_rate": {
            "unit": "%",
            "current": 4.7,
            "baseline": 0.3,
            "trend": "rising",
            "anomaly": True
        },
        "cpu": {
            "unit": "%",
            "current": 45,
            "baseline": 38,
            "trend": "stable",
            "anomaly": False
        },
        "memory": {
            "unit": "%",
            "current": 62,
            "baseline": 58,
            "trend": "stable",
            "anomaly": False
        }
    }
    
    def query_metrics(
        self, 
        service: str, 
        metric: str, 
        period_minutes: int = 60
    ) -> Dict:
        return {
            "service": service,
            "metric": metric,
            "period_minutes": period_minutes,
            "timestamp": datetime.now().isoformat(),
            "source": "mock",
            "data": self.MOCK_METRICS.get(metric, {})
        }
    
    def check_cluster_resources(
        self, 
        cluster: str, 
        namespace: Optional[str] = None
    ) -> Dict:
        return {
            "cluster": cluster,
            "namespace": namespace or "default",
            "timestamp": datetime.now().isoformat(),
            "source": "mock",
            "nodes": {"total": 12, "ready": 12},
            "resources": {
                "cpu": {"allocated": "78%", "in_use": "45%"},
                "memory": {"allocated": "82%", "in_use": "61%"}
            },
            "pods": {"running": 145, "pending": 0, "failed": 0}
        }


def get_metrics_provider() -> BaseMetricsProvider:
    """
    Factory function that returns the appropriate metrics provider
    based on integrations_config.
    
    Priority: Datadog → CloudWatch → Prometheus → Mock
    
    In demo mode (no configs), returns MockMetricsProvider.
    """
    if integrations.datadog.enabled:
        return DatadogMetricsProvider()
    
    if integrations.cloudwatch_metrics.enabled:
        from providers.aws_provider import CloudWatchMetricsProvider
        return CloudWatchMetricsProvider()
    
    if integrations.prometheus.enabled:
        return PrometheusMetricsProvider()
    
    return MockMetricsProvider()
