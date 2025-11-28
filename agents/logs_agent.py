"""
Agent specialized in logs and incidents analysis.
"""

from datetime import datetime, timedelta
from typing import Any

from langchain_core.tools import Tool

from agents.base_agent import BaseAgent
from services.cache_service import cache_service
from services.vector_db_service import vector_db_service


class LogsAgent(BaseAgent):
    
    name = "LogsAgent"
    description = "Specialist in logs and incident history analysis"
    
    system_prompt = """You are a logs and incidents analysis specialist.

Your role is to investigate error logs and search for historical patterns that help diagnose the problem.

## What you should analyze:
- Error logs in the problem period
- Most frequent error types
- Patterns and exception messages
- Similar incidents in the past
- Partner integration status

## Your output should be:
An objective analysis answering:
1. What errors are occurring?
2. What's the error volume and frequency?
3. Is there an identifiable pattern (same endpoint, same partner, etc.)?
4. Does a similar historical incident exist? How was it resolved?
5. What's the probability (HIGH/MEDIUM/LOW) of each identified cause?

Be direct and factual. Base your conclusions only on collected data."""

    # Mock data
    MOCK_LOGS = [
        {
            "timestamp_offset_minutes": 5,
            "level": "error",
            "message": "Connection timeout after 30000ms",
            "context": {
                "endpoint": "/api/v1/orders/confirm",
                "partner_id": 301,
                "trace_id": "abc123def456"
            },
            "occurrences": 47
        },
        {
            "timestamp_offset_minutes": 8,
            "level": "error",
            "message": "Database query exceeded timeout threshold",
            "context": {
                "query": "SELECT * FROM transactions WHERE status = 'pending'...",
                "duration_ms": 35000,
                "trace_id": "xyz789ghi012"
            },
            "occurrences": 23
        },
        {
            "timestamp_offset_minutes": 12,
            "level": "critical",
            "message": "Circuit breaker opened for partner integration",
            "context": {
                "partner": "partner-store",
                "partner_id": 301,
                "consecutive_failures": 15
            },
            "occurrences": 3
        }
    ]
    
    MOCK_PARTNER = {
        301: {
            "id": 301,
            "name": "Partner Store",
            "slug": "partner-store",
            "status": "degraded",
            "metrics": {
                "success_rate": 84.7,
                "avg_latency_ms": 2340,
                "p99_latency_ms": 8500,
                "requests_last_minute": 156,
                "errors_last_minute": 24
            },
            "circuit_breaker": {
                "status": "half_open",
                "consecutive_failures": 8,
                "last_success_offset_minutes": 3
            }
        }
    }
    
    def _get_tools(self) -> list[Tool]:
        """Returns agent tools."""
        return [
            Tool(
                name="get_error_logs",
                description="Gets error logs from a service in the specified period.",
                func=self._get_error_logs
            ),
            Tool(
                name="check_partner_status",
                description="Checks integration status with a specific partner.",
                func=self._check_partner_status
            ),
            Tool(
                name="search_similar_incidents",
                description="Searches historical similar incidents in vector database.",
                func=self._search_similar_incidents
            )
        ]
    
    def _get_error_logs(self, service: str, period_minutes: int = 30, level: str = "error") -> dict:
        """Gets error logs (with cache)."""
        
        params = {"service": service, "period": period_minutes, "level": level}
        
        def fetch():
            return self._mock_get_logs(service, period_minutes, level)
        
        result, from_cache = cache_service.get_or_fetch(
            prefix="logs",
            params=params,
            fetch_fn=fetch,
            ttl=60  # Cache logs for only 1 minute
        )
        
        if from_cache:
            self.log(f"   📦 Cache hit: logs/{service}")
        
        return result
    
    def _mock_get_logs(self, service: str, period_minutes: int = 30, level: str = "error") -> dict:
        """Mock: gets error logs."""
        now = datetime.now()
        
        errors = []
        for log in self.MOCK_LOGS:
            error = log.copy()
            error["timestamp"] = (now - timedelta(minutes=log["timestamp_offset_minutes"])).isoformat()
            del error["timestamp_offset_minutes"]
            errors.append(error)
        
        return {
            "service": service,
            "period_minutes": period_minutes,
            "min_level": level,
            "total_errors": sum(e["occurrences"] for e in errors),
            "grouped_errors": errors
        }
    
    def _check_partner_status(self, partner_id: int) -> dict:
        """Checks partner status (with cache)."""
        
        params = {"partner_id": partner_id}
        
        def fetch():
            return self._mock_check_partner(partner_id)
        
        result, from_cache = cache_service.get_or_fetch(
            prefix="partner",
            params=params,
            fetch_fn=fetch,
            ttl=120  # Cache partner for 2 minutes
        )
        
        if from_cache:
            self.log(f"   📦 Cache hit: partner/{partner_id}")
        
        return result
    
    def _mock_check_partner(self, partner_id: int) -> dict:
        """Mock: checks partner status."""
        now = datetime.now()
        
        if partner_id in self.MOCK_PARTNER:
            data = self.MOCK_PARTNER[partner_id].copy()
            
            # Adjust circuit breaker timestamp
            if "circuit_breaker" in data:
                cb = data["circuit_breaker"].copy()
                offset = cb.pop("last_success_offset_minutes", 0)
                cb["last_success"] = (now - timedelta(minutes=offset)).isoformat()
                data["circuit_breaker"] = cb
            
            return data
        
        return {
            "id": partner_id,
            "name": f"Partner {partner_id}",
            "status": "healthy",
            "metrics": {
                "success_rate": 99.2,
                "avg_latency_ms": 180,
                "requests_last_minute": 89,
                "errors_last_minute": 1
            }
        }
    
    def _search_similar_incidents(self, description: str, service: str = None) -> dict:
        """
        Searches similar incidents.
        Uses vector database if available, otherwise uses mock.
        """
        # Try to search in vector database
        if vector_db_service.is_connected:
            query = f"{description} {service or ''}"
            incidents = vector_db_service.search_similar(query, limit=3)
            
            if incidents:
                self.log(f"   🔍 Vector search: {len(incidents)} incidents found")
                return {
                    "query": description,
                    "service_filter": service,
                    "source": "vector_db",
                    "total_found": len(incidents),
                    "incidents": incidents
                }
        
        # Fallback to mock
        return self._mock_search_incidents(description, service)
    
    def _mock_search_incidents(self, description: str, service: str = None) -> dict:
        """Mock: searches historical incidents."""
        
        incidents = [
            {
                "id": "INC-2025-0892",
                "date": "2025-10-15",
                "title": "Throughput drop after deploy",
                "service": "payment-confirmation-service",
                "root_cause": "N+1 query introduced in new code",
                "resolution": "Rollback + fix query",
                "resolution_time_minutes": 45,
                "similarity_score": 0.87
            },
            {
                "id": "INC-2025-0756",
                "date": "2025-09-22",
                "title": "Partner integration timeout",
                "service": "order-processing-api",
                "root_cause": "Partner instability on their side",
                "resolution": "Wait for normalization + adjust timeout",
                "resolution_time_minutes": 120,
                "similarity_score": 0.72
            }
        ]
        
        if service:
            incidents = [i for i in incidents if service in i.get("service", "")]
        
        return {
            "query": description,
            "service_filter": service,
            "source": "mock",
            "total_found": len(incidents),
            "incidents": incidents
        }
    
    def _get_mock_analysis(self, context: str) -> dict:
        """Returns mock analysis for demo mode."""
        
        cache_hits = 0
        
        # Simulate tool calls
        self.log('   🔧 get_error_logs: {"service": "payment-confirmation-service", "period_minutes": 30}')
        
        params_logs = {"service": "payment-confirmation-service", "period": 30, "level": "error"}
        if cache_service.get("logs", params_logs):
            self.log("   📦 Cache hit: logs")
            cache_hits += 1
        else:
            logs_data = self._mock_get_logs("payment-confirmation-service", 30, "error")
            cache_service.set("logs", params_logs, logs_data, ttl=60)
        
        self.log('   🔧 check_partner_status: {"partner_id": 301}')
        
        params_partner = {"partner_id": 301}
        if cache_service.get("partner", params_partner):
            self.log("   📦 Cache hit: partner/301")
            cache_hits += 1
        else:
            partner_data = self._mock_check_partner(301)
            cache_service.set("partner", params_partner, partner_data, ttl=120)
        
        self.log('   🔧 search_similar_incidents: {"description": "throughput drop transactions"}')
        
        # Check if vector database is available
        if vector_db_service.is_connected:
            self.log("   🔍 Vector search: querying history...")
        
        self.log("   ✓ Analysis completed")
        
        analysis = """## Logs and Incidents Analysis

**Errors found (last 30 min):**

| Error | Occurrences | Level |
|-------|-------------|-------|
| Connection timeout after 30000ms | 47 | error |
| Database query exceeded timeout | 23 | error |
| Circuit breaker opened | 3 | critical |

**Identified patterns:**
- Errors concentrated on `/api/v1/orders/confirm` endpoint
- Affected partner: Partner Store (ID: 301)
- Database query exceeding timeout (35s)

**Partner Store (301) status:**
- Status: DEGRADED ⚠️
- Success rate: 84.7%
- Average latency: 2340ms
- Circuit breaker: half_open (8 consecutive failures)

**Similar incidents found:**

1. **INC-2025-0892** (similarity: 87%)
   - Problem: Throughput drop after deploy
   - Cause: N+1 query introduced in new code
   - Resolution: Rollback + fix query
   - Time: 45 min

2. **INC-2025-0756** (similarity: 72%)
   - Problem: Partner integration timeout
   - Cause: Partner instability on their side
   - Resolution: Adjust timeout + wait
   - Time: 120 min

**Cause probability:**
- Problematic query in deploy: HIGH (match with INC-2025-0892)
- Partner issue: MEDIUM (degraded but may be cascade effect)"""

        return {
            "agent": self.name,
            "analysis": analysis,
            "collected_data": [
                {"tool": "get_error_logs", "service": "payment-confirmation-service"},
                {"tool": "check_partner_status", "partner_id": 301},
                {"tool": "search_similar_incidents", "query": "throughput drop"}
            ],
            "cache_hits": cache_hits
        }
