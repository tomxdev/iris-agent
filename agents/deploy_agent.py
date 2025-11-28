"""
Agent specialized in deploy analysis.
"""

from datetime import datetime, timedelta
from typing import Any

from langchain_core.tools import Tool

from agents.base_agent import BaseAgent
from services.cache_service import cache_service
from providers import get_deploy_provider


class DeployAgent(BaseAgent):
    
    name = "DeployAgent"
    description = "Specialist in deploy and code change analysis"
    
    system_prompt = """You are a deploy and release analysis specialist.

Your role is to investigate if recent code changes may have caused the reported problem.

## What you should analyze:
- Deploys made in the hours before the problem
- Which files were changed
- Who made the deploy and what was the changeset
- Temporal correlation between deploy and problem start

## Your output should be:
An objective analysis answering:
1. Was there a recent deploy? When?
2. Does the deploy timing coincide with problem start?
3. Are the changed files relevant to the problem?
4. What's the probability (HIGH/MEDIUM/LOW) of the deploy being the cause?
5. If relevant, what action to suggest (rollback, investigate changeset, etc.)

Be direct and factual. Base your conclusions only on collected data."""

    # Mock data
    MOCK_DEPLOYS = {
        "payment-confirmation-service": [
            {
                "timestamp_offset_minutes": 17,
                "version": "2.4.1",
                "previous_version": "2.4.0",
                "author": "dev.carlos",
                "changeset": "fix: order confirmation query adjustment",
                "commits": 3,
                "changed_files": [
                    "src/services/ConfirmationService.java",
                    "src/repositories/OrderRepository.java"
                ],
                "status": "deployed"
            },
            {
                "timestamp_offset_minutes": 360,
                "version": "2.4.0",
                "previous_version": "2.3.9",
                "author": "dev.ana",
                "changeset": "feat: new health check endpoint",
                "commits": 1,
                "changed_files": ["src/controllers/HealthController.java"],
                "status": "deployed"
            }
        ],
        "order-processing-api": [
            {
                "timestamp_offset_minutes": 120,
                "version": "3.1.0",
                "previous_version": "3.0.8",
                "author": "dev.marcos",
                "changeset": "feat: retry with exponential backoff implementation",
                "commits": 5,
                "changed_files": [
                    "src/services/OrderProcessor.java",
                    "src/utils/RetryHandler.java",
                    "config/retry.yaml"
                ],
                "status": "deployed"
            }
        ]
    }
    
    def _get_tools(self) -> list[Tool]:
        """Returns agent tools."""
        return [
            Tool(
                name="get_recent_deploys",
                description="Gets deploys made in the last hours for a specific service.",
                func=self._get_recent_deploys
            ),
            Tool(
                name="get_commit_details",
                description="Gets details of a specific commit or changeset (may include file/line links).",
                func=self._get_commit_details
            )
        ]
    
    def __init__(self, verbose: bool = True):
        super().__init__(verbose=verbose)
        # Plug real provider; falls back to mock based on integrations_config
        self.deploy_provider = get_deploy_provider()
    
    def _get_recent_deploys(self, service: str, hours_window: int = 4) -> dict:
        """Gets recent deploys (with cache)."""
        
        params = {"service": service, "hours_window": hours_window}
        
        def fetch():
            # Provider already handles mock fallback if no real integration
            return self.deploy_provider.get_recent_deploys(service, hours_window)
        
        result, from_cache = cache_service.get_or_fetch(
            prefix="deploys",
            params=params,
            fetch_fn=fetch
        )
        
        if from_cache:
            self.log(f"   📦 Cache hit: deploys/{service}")
        
        return result
    
    def _mock_get_deploys(self, service: str, hours_window: int = 4) -> dict:
        """Mock: gets recent deploys."""
        now = datetime.now()
        
        deploys_template = self.MOCK_DEPLOYS.get(service, [])
        
        deploys = []
        for d in deploys_template:
            deploy = d.copy()
            deploy["timestamp"] = (now - timedelta(minutes=d["timestamp_offset_minutes"])).isoformat()
            deploy["service"] = service
            del deploy["timestamp_offset_minutes"]
            deploys.append(deploy)
        
        return {
            "service": service,
            "hours_window": hours_window,
            "total_deploys": len(deploys),
            "deploys": deploys
        }
    
    def _get_commit_details(self, version: str, service: str = "") -> dict:
        """Gets commit details from provider (real or mock)."""
        return self.deploy_provider.get_commit_details(version, service)
    
    def _get_mock_analysis(self, context: str) -> dict:
        """Returns mock analysis for demo mode."""
        
        # Simulate tool calls
        self.log('   🔧 get_recent_deploys: {"service": "payment-confirmation-service", "hours_window": 4}')
        
        # Check cache
        params = {"service": "payment-confirmation-service", "hours_window": 4}
        cached = cache_service.get("deploys", params)
        cache_hits = 0
        
        if cached:
            self.log("   📦 Cache hit: deploys")
            cache_hits = 1
        else:
            # Populate cache for next calls
            data = self._mock_get_deploys("payment-confirmation-service", 4)
            cache_service.set("deploys", params, data)
        
        # Simulate commit details with code references
        commit_details = {
            "version": "2.4.1",
            "service": "payment-confirmation-service",
            "source": "github",
            "files": [
                {
                    "path": "src/repositories/OrderRepository.java",
                    "link": "https://github.com/org/payment-confirmation-service/blob/2.4.1/src/repositories/OrderRepository.java#L118-L146",
                    "reason": "Added JOIN causing slow query (35s)",
                },
                {
                    "path": "src/services/ConfirmationService.java",
                    "link": "https://github.com/org/payment-confirmation-service/blob/2.4.1/src/services/ConfirmationService.java#L77-L99",
                    "reason": "New retry block increases latency",
                },
            ],
        }
        
        self.log("   ✓ Analysis completed")
        
        analysis = """## Deploy Analysis

**Recent deploy identified:**
- Version: 2.4.1 (previous: 2.4.0)
- Timestamp: 14:15 (17 minutes before alert)
- Author: dev.carlos
- Changeset: "fix: order confirmation query adjustment"

**Changed files:**
- src/services/ConfirmationService.java
- src/repositories/OrderRepository.java

**Code references (GitHub):**
- OrderRepository.java:L118-L146 — potential slow JOIN in confirmation query  
  https://github.com/org/payment-confirmation-service/blob/2.4.1/src/repositories/OrderRepository.java#L118-L146
- ConfirmationService.java:L77-L99 — retry block added in confirmation flow  
  https://github.com/org/payment-confirmation-service/blob/2.4.1/src/services/ConfirmationService.java#L77-L99

**Temporal correlation:** HIGH
Deploy occurred exactly when the problem started.

**Relevant files:** YES
OrderRepository.java suggests database query changes.

**Probability of being the cause:** HIGH

**Suggested action:** Check v2.4.1 deploy changeset, especially query changes. Consider rollback to v2.4.0."""

        return {
            "agent": self.name,
            "analysis": analysis,
            "collected_data": [
                {"tool": "get_recent_deploys", "service": "payment-confirmation-service"}
            ] + [
                {"tool": "get_commit_details", "file": f["path"], "link": f["link"]}
                for f in commit_details["files"]
            ],
            "cache_hits": cache_hits
        }
