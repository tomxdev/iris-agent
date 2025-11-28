"""
Agent specialized in metrics analysis.
"""

from datetime import datetime
from typing import Any

from langchain_core.tools import Tool

from agents.base_agent import BaseAgent
from services.cache_service import cache_service


class MetricsAgent(BaseAgent):
    
    name = "MetricsAgent"
    description = "Specialist in performance and infrastructure metrics analysis"
    
    system_prompt = """You are a systems metrics analysis specialist.

Your role is to investigate performance and infrastructure metrics to identify anomalies.

## What you should analyze:
- Latency (P50, P95, P99)
- Throughput (requests/min)
- Error rate
- CPU and memory usage
- Cluster resources

## Your output should be:
An objective analysis answering:
1. Which metrics are anomalous?
2. What's the anomaly magnitude (comparison with baseline)?
3. Is there correlation between different metrics?
4. Are infrastructure resources healthy?
5. What's the probability (HIGH/MEDIUM/LOW) of capacity/performance issue?

Be direct and factual. Base your conclusions only on collected data."""

    # Mock data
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
            "anomaly": True,
            "errors_by_type": {
                "timeout": 67,
                "connection_refused": 12,
                "internal_error": 21
            }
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
    
    MOCK_CLUSTER = {
        "nodes": {
            "total": 12,
            "ready": 12,
            "under_pressure": 0
        },
        "resources": {
            "cpu": {
                "allocated": "78%",
                "in_use": "45%",
                "status": "normal"
            },
            "memory": {
                "allocated": "82%",
                "in_use": "61%",
                "status": "normal"
            }
        },
        "pods": {
            "running": 145,
            "pending": 0,
            "failed": 0,
            "restarting": 2
        },
        "pods_with_recent_restart": [
            {
                "name": "payment-confirmation-service-7d8f9-xk2lm",
                "restarts": 2,
                "last_restart": "2025-11-27T14:20:00",
                "reason": "OOMKilled"
            }
        ]
    }
    
    def _get_tools(self) -> list[Tool]:
        """Returns agent tools."""
        return [
            Tool(
                name="query_metrics",
                description="Queries service metrics (latency, throughput, error_rate, cpu, memory).",
                func=self._query_metrics
            ),
            Tool(
                name="check_cluster_resources",
                description="Checks Kubernetes cluster resource utilization.",
                func=self._check_cluster_resources
            )
        ]
    
    def _query_metrics(self, service: str, metric: str = "latency", period_minutes: int = 60) -> dict:
        """Queries metrics (with cache)."""
        
        params = {"service": service, "metric": metric, "period": period_minutes}
        
        def fetch():
            return self._mock_query_metrics(service, metric, period_minutes)
        
        result, from_cache = cache_service.get_or_fetch(
            prefix="metrics",
            params=params,
            fetch_fn=fetch
        )
        
        if from_cache:
            self.log(f"   📦 Cache hit: metrics/{metric}")
        
        return result
    
    def _mock_query_metrics(self, service: str, metric: str, period_minutes: int = 60) -> dict:
        """Mock: queries metrics."""
        return {
            "service": service,
            "metric": metric,
            "period_minutes": period_minutes,
            "timestamp": datetime.now().isoformat(),
            "data": self.MOCK_METRICS.get(metric, {})
        }
    
    def _check_cluster_resources(self, cluster: str, namespace: str = None) -> dict:
        """Checks cluster resources (with cache)."""
        
        params = {"cluster": cluster, "namespace": namespace}
        
        def fetch():
            return self._mock_check_cluster(cluster, namespace)
        
        result, from_cache = cache_service.get_or_fetch(
            prefix="cluster",
            params=params,
            fetch_fn=fetch
        )
        
        if from_cache:
            self.log(f"   📦 Cache hit: cluster/{cluster}")
        
        return result
    
    def _mock_check_cluster(self, cluster: str, namespace: str = None) -> dict:
        """Mock: checks cluster resources."""
        data = self.MOCK_CLUSTER.copy()
        data["cluster"] = cluster
        data["namespace"] = namespace or "default"
        data["timestamp"] = datetime.now().isoformat()
        return data
    
    def _get_mock_analysis(self, context: str) -> dict:
        """Returns mock analysis for demo mode."""
        
        cache_hits = 0
        
        # Simulate tool calls with cache
        for metric in ["latency", "throughput", "error_rate"]:
            self.log(f'   🔧 query_metrics: {{"service": "payment-confirmation-service", "metric": "{metric}"}}')
            
            params = {"service": "payment-confirmation-service", "metric": metric, "period": 60}
            cached = cache_service.get("metrics", params)
            
            if cached:
                self.log(f"   📦 Cache hit: metrics/{metric}")
                cache_hits += 1
            else:
                data = self._mock_query_metrics("payment-confirmation-service", metric, 60)
                cache_service.set("metrics", params, data)
        
        self.log('   🔧 check_cluster_resources: {"cluster": "k8s-prod-01"}')
        
        params_cluster = {"cluster": "k8s-prod-01", "namespace": None}
        cached_cluster = cache_service.get("cluster", params_cluster)
        
        if cached_cluster:
            self.log("   📦 Cache hit: cluster")
            cache_hits += 1
        else:
            cluster_data = self._mock_check_cluster("k8s-prod-01", None)
            cache_service.set("cluster", params_cluster, cluster_data)
        
        self.log("   ✓ Analysis completed")
        
        analysis = """## Metrics Analysis

**Anomalous metrics:**

| Metric | Current | Baseline | Variation |
|--------|---------|----------|-----------|
| Latency P99 | 1250ms | 450ms | +177% ⚠️ |
| Throughput | 523 req/min | 890 req/min | -41% ⚠️ |
| Error Rate | 4.7% | 0.3% | +1467% ⚠️ |
| CPU | 45% | 38% | +18% ✓ |
| Memory | 62% | 58% | +7% ✓ |

**Errors by type:**
- Timeout: 67 occurrences
- Connection Refused: 12 occurrences
- Internal Error: 21 occurrences

**Cluster resources:** NORMAL
- Nodes: 12/12 ready
- CPU in use: 45%
- Memory in use: 61%

**Pods with issues:**
- payment-confirmation-service-7d8f9-xk2lm: 2 restarts (OOMKilled)

**Correlation:** 
High latency → Low throughput → Errors increase (typical degradation cascade)

**Probability of capacity issue:** LOW
Cluster resources are healthy. Problem appears to be application-level, not infrastructure."""

        return {
            "agent": self.name,
            "analysis": analysis,
            "collected_data": [
                {"tool": "query_metrics", "metric": "latency"},
                {"tool": "query_metrics", "metric": "throughput"},
                {"tool": "query_metrics", "metric": "error_rate"},
                {"tool": "check_cluster_resources", "cluster": "k8s-prod-01"}
            ],
            "cache_hits": cache_hits
        }
