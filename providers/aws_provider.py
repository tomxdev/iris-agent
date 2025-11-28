"""
AWS CloudWatch providers for logs and metrics.
Supports CloudWatch Logs and CloudWatch Metrics.
Falls back to mock data when AWS is not configured.
"""

import logging
from datetime import datetime, timedelta
from typing import Dict, List, Optional

from providers.base_provider import BaseLogsProvider, BaseMetricsProvider
from integrations_config import integrations

logger = logging.getLogger(__name__)

# Try to import boto3, but don't fail if not installed
try:
    import boto3
    from botocore.exceptions import ClientError, NoCredentialsError
    BOTO3_AVAILABLE = True
except ImportError:
    BOTO3_AVAILABLE = False
    logger.warning("boto3 not installed. AWS providers will use mock data.")


class CloudWatchLogsProvider(BaseLogsProvider):
    """AWS CloudWatch Logs provider implementation."""
    
    def __init__(self):
        self.config = integrations.cloudwatch_logs
        self._client = None
        self._connected = False
        self._connect()
    
    def _connect(self):
        """Initializes CloudWatch Logs client."""
        if not BOTO3_AVAILABLE:
            logger.warning("boto3 not available, using mock data")
            return
        
        if not self.config.enabled:
            return
        
        try:
            # Use explicit credentials if provided, otherwise use IAM role/env
            if self.config.access_key_id and self.config.secret_access_key:
                self._client = boto3.client(
                    'logs',
                    region_name=self.config.region,
                    aws_access_key_id=self.config.access_key_id,
                    aws_secret_access_key=self.config.secret_access_key
                )
            else:
                self._client = boto3.client(
                    'logs',
                    region_name=self.config.region
                )
            
            # Test connection
            self._client.describe_log_groups(limit=1)
            self._connected = True
            logger.info(f"CloudWatch Logs connected (region: {self.config.region})")
            
        except (ClientError, NoCredentialsError) as e:
            logger.warning(f"CloudWatch Logs connection failed: {e}. Using mock data.")
            self._connected = False
    
    @property
    def is_connected(self) -> bool:
        return self._connected and self._client is not None
    
    def get_error_logs(
        self, 
        service: str, 
        period_minutes: int = 30, 
        level: str = "error"
    ) -> Dict:
        """Gets error logs from CloudWatch Logs."""
        
        # Fallback to mock if not connected
        if not self.is_connected:
            return self._get_mock_logs(service, period_minutes, level)
        
        try:
            end_time = int(datetime.now().timestamp() * 1000)
            start_time = end_time - (period_minutes * 60 * 1000)
            
            # Determine log group (use config or derive from service)
            log_group = self.config.log_group or f"/aws/ecs/{service}"
            
            # Query logs with filter pattern
            filter_pattern = f'?{level.upper()} ?{level.capitalize()} ?"{level}"'
            
            response = self._client.filter_log_events(
                logGroupName=log_group,
                startTime=start_time,
                endTime=end_time,
                filterPattern=filter_pattern,
                limit=100
            )
            
            events = response.get('events', [])
            
            # Group errors by message pattern
            grouped = self._group_log_events(events)
            
            return {
                "service": service,
                "period_minutes": period_minutes,
                "min_level": level,
                "source": "cloudwatch_logs",
                "log_group": log_group,
                "total_errors": len(events),
                "grouped_errors": grouped
            }
            
        except ClientError as e:
            logger.error(f"CloudWatch Logs query failed: {e}")
            return self._get_mock_logs(service, period_minutes, level)
    
    def _group_log_events(self, events: List[Dict]) -> List[Dict]:
        """Groups log events by message pattern."""
        groups = {}
        
        for event in events:
            message = event.get('message', '')[:100]
            
            # Simple grouping by first 50 chars
            key = message[:50] if len(message) > 50 else message
            
            if key not in groups:
                groups[key] = {
                    "message": message,
                    "level": "error",
                    "occurrences": 0,
                    "first_seen": event.get('timestamp'),
                    "last_seen": event.get('timestamp'),
                    "log_stream": event.get('logStreamName', '')
                }
            
            groups[key]["occurrences"] += 1
            groups[key]["last_seen"] = event.get('timestamp')
        
        return list(groups.values())
    
    def _get_mock_logs(self, service: str, period_minutes: int, level: str) -> Dict:
        """Returns mock log data for demo mode."""
        return {
            "service": service,
            "period_minutes": period_minutes,
            "min_level": level,
            "source": "mock",
            "total_errors": 73,
            "grouped_errors": [
                {
                    "message": "Connection timeout after 30000ms",
                    "level": "error",
                    "occurrences": 47
                },
                {
                    "message": "Database query exceeded timeout threshold",
                    "level": "error",
                    "occurrences": 23
                },
                {
                    "message": "Circuit breaker opened for partner integration",
                    "level": "critical",
                    "occurrences": 3
                }
            ]
        }
    
    def check_partner_status(self, partner_id: int) -> Dict:
        """Checks partner status via CloudWatch Logs."""
        
        if not self.is_connected:
            return self._get_mock_partner_status(partner_id)
        
        try:
            end_time = int(datetime.now().timestamp() * 1000)
            start_time = end_time - (5 * 60 * 1000)  # Last 5 minutes
            
            log_group = self.config.log_group or "/aws/ecs/partner-integration"
            
            # Search for partner-related errors
            response = self._client.filter_log_events(
                logGroupName=log_group,
                startTime=start_time,
                endTime=end_time,
                filterPattern=f'partner_id={partner_id} ERROR',
                limit=50
            )
            
            error_count = len(response.get('events', []))
            
            return {
                "id": partner_id,
                "status": "degraded" if error_count > 10 else "healthy",
                "source": "cloudwatch_logs",
                "metrics": {
                    "recent_errors": error_count
                }
            }
            
        except ClientError as e:
            logger.error(f"CloudWatch partner check failed: {e}")
            return self._get_mock_partner_status(partner_id)
    
    def _get_mock_partner_status(self, partner_id: int) -> Dict:
        """Returns mock partner status for demo mode."""
        return {
            "id": partner_id,
            "name": f"Partner {partner_id}",
            "status": "degraded",
            "source": "mock",
            "metrics": {
                "success_rate": 84.7,
                "avg_latency_ms": 2340,
                "requests_last_minute": 156,
                "errors_last_minute": 24
            },
            "circuit_breaker": {
                "status": "half_open",
                "consecutive_failures": 8
            }
        }


class CloudWatchMetricsProvider(BaseMetricsProvider):
    """AWS CloudWatch Metrics provider implementation."""
    
    def __init__(self):
        self.config = integrations.cloudwatch_metrics
        self._client = None
        self._connected = False
        self._connect()
    
    def _connect(self):
        """Initializes CloudWatch Metrics client."""
        if not BOTO3_AVAILABLE:
            logger.warning("boto3 not available, using mock data")
            return
        
        if not self.config.enabled:
            return
        
        try:
            if self.config.access_key_id and self.config.secret_access_key:
                self._client = boto3.client(
                    'cloudwatch',
                    region_name=self.config.region,
                    aws_access_key_id=self.config.access_key_id,
                    aws_secret_access_key=self.config.secret_access_key
                )
            else:
                self._client = boto3.client(
                    'cloudwatch',
                    region_name=self.config.region
                )
            
            # Test connection
            self._client.list_metrics(Limit=1)
            self._connected = True
            logger.info(f"CloudWatch Metrics connected (region: {self.config.region})")
            
        except (ClientError, NoCredentialsError) as e:
            logger.warning(f"CloudWatch Metrics connection failed: {e}. Using mock data.")
            self._connected = False
    
    @property
    def is_connected(self) -> bool:
        return self._connected and self._client is not None
    
    def query_metrics(
        self, 
        service: str, 
        metric: str, 
        period_minutes: int = 60
    ) -> Dict:
        """Queries metrics from CloudWatch."""
        
        if not self.is_connected:
            return self._get_mock_metrics(service, metric, period_minutes)
        
        try:
            end_time = datetime.utcnow()
            start_time = end_time - timedelta(minutes=period_minutes)
            
            # Map metric types to CloudWatch metric names
            metric_mapping = {
                "latency": {
                    "name": "TargetResponseTime",
                    "namespace": "AWS/ApplicationELB",
                    "stat": "p99"
                },
                "throughput": {
                    "name": "RequestCount",
                    "namespace": "AWS/ApplicationELB",
                    "stat": "Sum"
                },
                "error_rate": {
                    "name": "HTTPCode_Target_5XX_Count",
                    "namespace": "AWS/ApplicationELB",
                    "stat": "Sum"
                },
                "cpu": {
                    "name": "CPUUtilization",
                    "namespace": self.config.namespace,
                    "stat": "Average"
                },
                "memory": {
                    "name": "MemoryUtilization",
                    "namespace": self.config.namespace,
                    "stat": "Average"
                }
            }
            
            metric_config = metric_mapping.get(metric, metric_mapping["latency"])
            
            response = self._client.get_metric_statistics(
                Namespace=metric_config["namespace"],
                MetricName=metric_config["name"],
                Dimensions=[
                    {"Name": "ServiceName", "Value": service}
                ],
                StartTime=start_time,
                EndTime=end_time,
                Period=300,  # 5 minute periods
                Statistics=[metric_config["stat"]] if metric_config["stat"] != "p99" else [],
                ExtendedStatistics=["p99"] if metric_config["stat"] == "p99" else []
            )
            
            datapoints = response.get('Datapoints', [])
            
            if not datapoints:
                return self._get_mock_metrics(service, metric, period_minutes)
            
            # Sort by timestamp
            datapoints.sort(key=lambda x: x['Timestamp'])
            
            # Get current and calculate baseline
            stat_key = metric_config["stat"] if metric_config["stat"] != "p99" else "ExtendedStatistics"
            
            values = []
            for dp in datapoints:
                if metric_config["stat"] == "p99":
                    val = dp.get('ExtendedStatistics', {}).get('p99')
                else:
                    val = dp.get(metric_config["stat"])
                if val is not None:
                    values.append(val)
            
            if not values:
                return self._get_mock_metrics(service, metric, period_minutes)
            
            current = values[-1]
            baseline = sum(values) / len(values)
            
            return {
                "service": service,
                "metric": metric,
                "period_minutes": period_minutes,
                "timestamp": datetime.now().isoformat(),
                "source": "cloudwatch_metrics",
                "data": {
                    "current": current,
                    "baseline": baseline,
                    "trend": "rising" if current > baseline * 1.1 else "falling" if current < baseline * 0.9 else "stable",
                    "anomaly": abs(current - baseline) / baseline > 0.2 if baseline else False
                }
            }
            
        except ClientError as e:
            logger.error(f"CloudWatch Metrics query failed: {e}")
            return self._get_mock_metrics(service, metric, period_minutes)
    
    def _get_mock_metrics(self, service: str, metric: str, period_minutes: int) -> Dict:
        """Returns mock metrics for demo mode."""
        
        mock_data = {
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
        
        return {
            "service": service,
            "metric": metric,
            "period_minutes": period_minutes,
            "timestamp": datetime.now().isoformat(),
            "source": "mock",
            "data": mock_data.get(metric, {})
        }
    
    def check_cluster_resources(
        self, 
        cluster: str, 
        namespace: Optional[str] = None
    ) -> Dict:
        """Checks EKS/ECS cluster resources via CloudWatch."""
        
        if not self.is_connected:
            return self._get_mock_cluster(cluster, namespace)
        
        try:
            end_time = datetime.utcnow()
            start_time = end_time - timedelta(minutes=5)
            
            metrics_to_query = [
                ("CPUUtilization", "Average"),
                ("MemoryUtilization", "Average")
            ]
            
            results = {}
            for metric_name, stat in metrics_to_query:
                response = self._client.get_metric_statistics(
                    Namespace=self.config.namespace,
                    MetricName=metric_name,
                    Dimensions=[
                        {"Name": "ClusterName", "Value": cluster}
                    ],
                    StartTime=start_time,
                    EndTime=end_time,
                    Period=300,
                    Statistics=[stat]
                )
                
                datapoints = response.get('Datapoints', [])
                if datapoints:
                    results[metric_name.lower().replace('utilization', '')] = {
                        "current": datapoints[-1].get(stat),
                        "unit": "%"
                    }
            
            return {
                "cluster": cluster,
                "namespace": namespace,
                "timestamp": datetime.now().isoformat(),
                "source": "cloudwatch_metrics",
                "resources": results
            }
            
        except ClientError as e:
            logger.error(f"CloudWatch cluster check failed: {e}")
            return self._get_mock_cluster(cluster, namespace)
    
    def _get_mock_cluster(self, cluster: str, namespace: Optional[str]) -> Dict:
        """Returns mock cluster data for demo mode."""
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
