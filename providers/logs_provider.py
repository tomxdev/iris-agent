"""
Logs providers implementations.
Supports Datadog, Elasticsearch, Loki, and Mock.
"""

import requests
from datetime import datetime, timedelta
from typing import Dict, Optional

from providers.base_provider import BaseLogsProvider
from integrations_config import integrations


class DatadogLogsProvider(BaseLogsProvider):
    """Datadog logs provider implementation."""
    
    def __init__(self):
        self.config = integrations.datadog
        self.base_url = f"https://api.{self.config.site}"
        self.headers = {
            "DD-API-KEY": self.config.api_key,
            "DD-APPLICATION-KEY": self.config.app_key,
            "Content-Type": "application/json"
        }
    
    def get_error_logs(
        self, 
        service: str, 
        period_minutes: int = 30, 
        level: str = "error"
    ) -> Dict:
        """Gets error logs from Datadog."""
        
        now = datetime.now()
        start = now - timedelta(minutes=period_minutes)
        
        try:
            response = requests.post(
                f"{self.base_url}/api/v2/logs/events/search",
                headers=self.headers,
                json={
                    "filter": {
                        "from": start.isoformat() + "Z",
                        "to": now.isoformat() + "Z",
                        "query": f"service:{service} status:{level}"
                    },
                    "options": {
                        "timezone": "UTC"
                    },
                    "page": {
                        "limit": 100
                    }
                },
                timeout=30
            )
            response.raise_for_status()
            data = response.json()
            
            return {
                "service": service,
                "period_minutes": period_minutes,
                "min_level": level,
                "source": "datadog",
                "total_errors": len(data.get("data", [])),
                "grouped_errors": self._group_errors(data.get("data", []))
            }
            
        except Exception as e:
            return {
                "service": service,
                "error": str(e),
                "source": "datadog"
            }
    
    def _group_errors(self, logs: list) -> list:
        """Groups logs by message pattern."""
        groups = {}
        for log in logs:
            attrs = log.get("attributes", {})
            message = attrs.get("message", "Unknown error")[:100]
            
            if message not in groups:
                groups[message] = {
                    "message": message,
                    "level": attrs.get("status", "error"),
                    "occurrences": 0,
                    "first_seen": attrs.get("timestamp"),
                    "last_seen": attrs.get("timestamp")
                }
            
            groups[message]["occurrences"] += 1
            groups[message]["last_seen"] = attrs.get("timestamp")
        
        return list(groups.values())
    
    def check_partner_status(self, partner_id: int) -> Dict:
        """Checks partner status via Datadog metrics."""
        
        now = int(datetime.now().timestamp())
        start = now - 300  # Last 5 minutes
        
        try:
            # Query partner-specific metrics
            response = requests.get(
                f"{self.base_url}/api/v1/query",
                headers=self.headers,
                params={
                    "from": start,
                    "to": now,
                    "query": f"avg:partner.request.success_rate{{partner_id:{partner_id}}}"
                },
                timeout=30
            )
            response.raise_for_status()
            data = response.json()
            
            series = data.get("series", [])
            success_rate = 100.0
            if series and series[0].get("pointlist"):
                success_rate = series[0]["pointlist"][-1][1]
            
            return {
                "id": partner_id,
                "status": "healthy" if success_rate > 95 else "degraded",
                "source": "datadog",
                "metrics": {
                    "success_rate": success_rate
                }
            }
            
        except Exception as e:
            return {
                "id": partner_id,
                "error": str(e),
                "source": "datadog"
            }


class ElasticsearchLogsProvider(BaseLogsProvider):
    """Elasticsearch logs provider implementation."""
    
    def __init__(self):
        self.config = integrations.elasticsearch
        self.base_url = self.config.url
        self.auth = None
        if self.config.username and self.config.password:
            self.auth = (self.config.username, self.config.password)
    
    def get_error_logs(
        self, 
        service: str, 
        period_minutes: int = 30, 
        level: str = "error"
    ) -> Dict:
        """Gets error logs from Elasticsearch."""
        
        now = datetime.now()
        start = now - timedelta(minutes=period_minutes)
        
        query = {
            "query": {
                "bool": {
                    "must": [
                        {"match": {"service": service}},
                        {"match": {"level": level}},
                        {"range": {
                            "@timestamp": {
                                "gte": start.isoformat(),
                                "lte": now.isoformat()
                            }
                        }}
                    ]
                }
            },
            "size": 100,
            "aggs": {
                "by_message": {
                    "terms": {"field": "message.keyword", "size": 20}
                }
            }
        }
        
        try:
            response = requests.post(
                f"{self.base_url}/{self.config.index_pattern}/_search",
                auth=self.auth,
                json=query,
                timeout=30
            )
            response.raise_for_status()
            data = response.json()
            
            return {
                "service": service,
                "period_minutes": period_minutes,
                "min_level": level,
                "source": "elasticsearch",
                "total_errors": data.get("hits", {}).get("total", {}).get("value", 0),
                "grouped_errors": self._parse_aggregations(data)
            }
            
        except Exception as e:
            return {
                "service": service,
                "error": str(e),
                "source": "elasticsearch"
            }
    
    def _parse_aggregations(self, data: Dict) -> list:
        """Parses Elasticsearch aggregations."""
        buckets = data.get("aggregations", {}).get("by_message", {}).get("buckets", [])
        return [
            {
                "message": b.get("key", "Unknown"),
                "occurrences": b.get("doc_count", 0),
                "level": "error"
            }
            for b in buckets
        ]
    
    def check_partner_status(self, partner_id: int) -> Dict:
        """Checks partner status via Elasticsearch logs."""
        
        now = datetime.now()
        start = now - timedelta(minutes=5)
        
        # Count success vs errors for partner
        query = {
            "query": {
                "bool": {
                    "must": [
                        {"match": {"partner_id": partner_id}},
                        {"range": {"@timestamp": {"gte": start.isoformat()}}}
                    ]
                }
            },
            "size": 0,
            "aggs": {
                "by_status": {
                    "terms": {"field": "status.keyword"}
                }
            }
        }
        
        try:
            response = requests.post(
                f"{self.base_url}/{self.config.index_pattern}/_search",
                auth=self.auth,
                json=query,
                timeout=30
            )
            response.raise_for_status()
            data = response.json()
            
            buckets = data.get("aggregations", {}).get("by_status", {}).get("buckets", [])
            total = sum(b.get("doc_count", 0) for b in buckets)
            errors = sum(b.get("doc_count", 0) for b in buckets if b.get("key") == "error")
            
            success_rate = ((total - errors) / total * 100) if total > 0 else 100
            
            return {
                "id": partner_id,
                "status": "healthy" if success_rate > 95 else "degraded",
                "source": "elasticsearch",
                "metrics": {
                    "success_rate": success_rate,
                    "total_requests": total,
                    "errors": errors
                }
            }
            
        except Exception as e:
            return {
                "id": partner_id,
                "error": str(e),
                "source": "elasticsearch"
            }


class MockLogsProvider(BaseLogsProvider):
    """Mock logs provider for demo mode."""
    
    def get_error_logs(
        self, 
        service: str, 
        period_minutes: int = 30, 
        level: str = "error"
    ) -> Dict:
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


class SentryLogsProvider(BaseLogsProvider):
    """Sentry error tracking provider implementation."""
    
    def __init__(self):
        self.config = integrations.sentry
        self.base_url = self.config.base_url
        self.headers = {
            "Authorization": f"Bearer {self.config.auth_token}",
            "Content-Type": "application/json"
        }
    
    def get_error_logs(
        self, 
        service: str, 
        period_minutes: int = 30, 
        level: str = "error"
    ) -> Dict:
        """Gets error issues from Sentry."""
        
        try:
            # Get recent issues for the project
            response = requests.get(
                f"{self.base_url}/projects/{self.config.org_slug}/{self.config.project_slug}/issues/",
                headers=self.headers,
                params={
                    "query": f"is:unresolved level:{level}",
                    "statsPeriod": f"{period_minutes}m",
                    "limit": 50
                },
                timeout=30
            )
            response.raise_for_status()
            issues = response.json()
            
            grouped_errors = []
            for issue in issues:
                grouped_errors.append({
                    "id": issue.get("id"),
                    "message": issue.get("title", "Unknown error"),
                    "culprit": issue.get("culprit", ""),
                    "level": issue.get("level", "error"),
                    "occurrences": issue.get("count", 1),
                    "users_affected": issue.get("userCount", 0),
                    "first_seen": issue.get("firstSeen"),
                    "last_seen": issue.get("lastSeen"),
                    "permalink": issue.get("permalink")
                })
            
            return {
                "service": service,
                "period_minutes": period_minutes,
                "min_level": level,
                "source": "sentry",
                "total_errors": sum(e["occurrences"] for e in grouped_errors),
                "total_issues": len(grouped_errors),
                "grouped_errors": grouped_errors
            }
            
        except Exception as e:
            return {
                "service": service,
                "error": str(e),
                "source": "sentry"
            }
    
    def get_issue_details(self, issue_id: str) -> Dict:
        """Gets detailed information about a Sentry issue."""
        
        try:
            response = requests.get(
                f"{self.base_url}/issues/{issue_id}/",
                headers=self.headers,
                timeout=30
            )
            response.raise_for_status()
            issue = response.json()
            
            # Get latest event for stack trace
            events_response = requests.get(
                f"{self.base_url}/issues/{issue_id}/events/latest/",
                headers=self.headers,
                timeout=30
            )
            latest_event = events_response.json() if events_response.ok else {}
            
            return {
                "id": issue.get("id"),
                "title": issue.get("title"),
                "culprit": issue.get("culprit"),
                "level": issue.get("level"),
                "status": issue.get("status"),
                "occurrences": issue.get("count"),
                "users_affected": issue.get("userCount"),
                "first_seen": issue.get("firstSeen"),
                "last_seen": issue.get("lastSeen"),
                "source": "sentry",
                "stack_trace": self._extract_stack_trace(latest_event),
                "tags": issue.get("tags", []),
                "release": self._extract_release(latest_event),
                "breadcrumbs": self._extract_breadcrumbs(latest_event)
            }
            
        except Exception as e:
            return {
                "id": issue_id,
                "error": str(e),
                "source": "sentry"
            }
    
    def _extract_stack_trace(self, event: Dict) -> list:
        """Extracts stack trace from Sentry event."""
        
        entries = event.get("entries", [])
        for entry in entries:
            if entry.get("type") == "exception":
                exceptions = entry.get("data", {}).get("values", [])
                if exceptions:
                    exc = exceptions[0]
                    frames = exc.get("stacktrace", {}).get("frames", [])
                    return [
                        {
                            "filename": f.get("filename", ""),
                            "function": f.get("function", ""),
                            "line_number": f.get("lineNo"),
                            "context": f.get("context", []),
                            "in_app": f.get("inApp", False)
                        }
                        for f in frames[-10:]  # Last 10 frames
                    ]
        return []
    
    def _extract_release(self, event: Dict) -> Optional[str]:
        """Extracts release version from Sentry event."""
        return event.get("release", {}).get("version") if isinstance(event.get("release"), dict) else event.get("release")
    
    def _extract_breadcrumbs(self, event: Dict) -> list:
        """Extracts breadcrumbs (actions before error) from Sentry event."""
        
        entries = event.get("entries", [])
        for entry in entries:
            if entry.get("type") == "breadcrumbs":
                crumbs = entry.get("data", {}).get("values", [])
                return [
                    {
                        "timestamp": c.get("timestamp"),
                        "category": c.get("category"),
                        "message": c.get("message"),
                        "level": c.get("level"),
                        "data": c.get("data")
                    }
                    for c in crumbs[-20:]  # Last 20 breadcrumbs
                ]
        return []
    
    def check_partner_status(self, partner_id: int) -> Dict:
        """
        Checks partner status via Sentry errors.
        Looks for errors related to partner integration.
        """
        
        try:
            response = requests.get(
                f"{self.base_url}/projects/{self.config.org_slug}/{self.config.project_slug}/issues/",
                headers=self.headers,
                params={
                    "query": f"is:unresolved partner_id:{partner_id}",
                    "statsPeriod": "5m",
                    "limit": 10
                },
                timeout=30
            )
            response.raise_for_status()
            issues = response.json()
            
            error_count = sum(i.get("count", 0) for i in issues)
            
            return {
                "id": partner_id,
                "status": "degraded" if error_count > 10 else "healthy",
                "source": "sentry",
                "metrics": {
                    "recent_errors": error_count,
                    "open_issues": len(issues)
                }
            }
            
        except Exception as e:
            return {
                "id": partner_id,
                "error": str(e),
                "source": "sentry"
            }


def get_logs_provider() -> BaseLogsProvider:
    """
    Factory function that returns the appropriate logs provider
    based on integrations_config.
    
    Priority: Sentry → CloudWatch → Datadog → Elasticsearch → Mock
    
    In demo mode (no configs), returns MockLogsProvider.
    """
    if integrations.sentry.enabled:
        return SentryLogsProvider()
    
    if integrations.cloudwatch_logs.enabled:
        from providers.aws_provider import CloudWatchLogsProvider
        return CloudWatchLogsProvider()
    
    if integrations.datadog.enabled:
        return DatadogLogsProvider()
    
    if integrations.elasticsearch.enabled:
        return ElasticsearchLogsProvider()
    
    # Loki would go here
    
    return MockLogsProvider()
