"""
Orchestrator - Coordinates sub-agents with pre-analysis and synthesizes final report.
"""

import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from typing import Optional

from langchain_core.prompts import ChatPromptTemplate
from langchain_core.output_parsers import StrOutputParser

from config import settings, get_llm
from agents import DeployAgent, MetricsAgent, LogsAgent
from services.cache_service import cache_service
from services.vector_db_service import vector_db_service
from services.report_service import report_service


SYNTHESIZER_PROMPT = """You are an incident analysis synthesis specialist.

You will receive analyses from three specialized agents:
1. DeployAgent: analyzed deploys and recent code changes
2. MetricsAgent: analyzed performance and infrastructure metrics
3. LogsAgent: analyzed error logs and historical incidents

## Your task:
Synthesize the analyses into a cohesive executive report that:
- Correlates findings from all three agents
- Identifies the most probable root cause
- Prioritizes hypotheses by probability (HIGH/MEDIUM/LOW)
- Suggests immediate actions and next steps
- If agents mention repository references (file/path/line/link), include them explicitly with the related hypothesis

## Report format:

🔍 ANOMALY ANALYSIS - {datetime}

**Alert:** [alert description]

---

**HYPOTHESES (by probability):**

1. [HIGH/MEDIUM/LOW] Hypothesis title
   - Evidence: [list of evidence from agents]
   - Suggested action: [what to do]

[repeat for each relevant hypothesis]

---

**CORRELATION:**
[Explain how findings from different agents relate to each other]

---

**IMMEDIATE RECOMMENDATION:**
→ [Main action to take now]

---

Be direct, factual and prioritize actionability."""


class Orchestrator:
    """Orchestrator that coordinates sub-agents."""
    
    def __init__(self, verbose: bool = True, parallel: bool = True):
        self.verbose = verbose
        self.parallel = parallel
        
        # Sub-agents
        self.agents = {
            "deploy": DeployAgent(verbose=verbose),
            "metrics": MetricsAgent(verbose=verbose),
            "logs": LogsAgent(verbose=verbose)
        }
        
        # Metrics
        self.total_cache_hits = 0
        self.pre_analysis_match = False
    
    def log(self, message: str):
        if self.verbose:
            print(message)
    
    def _connect_services(self):
        """Connects to infrastructure services."""
        
        # Redis
        if cache_service.connect():
            self.log("✓ Redis connected")
        else:
            self.log("⚠️  Redis unavailable - cache disabled")
        
        # Qdrant
        if vector_db_service.connect():
            self.log("✓ Qdrant connected")
            stats = vector_db_service.get_stats()
            self.log(f"  └─ {stats.get('total_incidents', 0)} incidents indexed")
        else:
            self.log("⚠️  Qdrant unavailable - pre-analysis disabled")
    
    def _pre_analysis(self, alert: str) -> Optional[dict]:
        """
        Pre-analysis: searches for similar incidents before triggering agents.
        If finds match with high similarity, returns previous resolution.
        """
        if not vector_db_service.is_connected:
            return None
        
        self.log("\n🔍 Running pre-analysis...")
        
        # Search similar incidents
        incidents = vector_db_service.search_similar(alert, limit=3)
        
        if not incidents:
            self.log("   No similar incident found")
            return None
        
        # Check if has match with high similarity
        best_match = incidents[0]
        score = best_match.get("similarity_score", 0)
        
        self.log(f"   Best match: {best_match.get('title', 'N/A')} (score: {score:.2f})")
        
        if score >= settings.similarity_threshold:
            self.log(f"   ✓ High match found! Returning previous resolution.")
            self.pre_analysis_match = True
            return best_match
        
        self.log(f"   Score below threshold ({settings.similarity_threshold}), proceeding with full analysis")
        return None
    
    def _extract_context(self, alert: str) -> dict:
        """Extracts information from alert."""
        
        context = {
            "raw_alert": alert,
            "service": None,
            "cluster": None,
            "partner_id": None
        }
        
        alert_lower = alert.lower()
        
        # Extract service
        for line in alert.split("\n"):
            if "service:" in line.lower():
                context["service"] = line.split(":")[-1].strip()
                break
        
        # Extract cluster
        for line in alert.split("\n"):
            if "cluster:" in line.lower():
                context["cluster"] = line.split(":")[-1].strip()
                break
        
        # Extract partner
        if "301" in alert:
            context["partner_id"] = 301
        
        return context
    
    def _prepare_agent_contexts(self, context: dict) -> dict:
        """Prepares specific context for each agent."""
        
        base = f"Alert received:\n{context['raw_alert']}\n\n"
        
        return {
            "deploy": base + f"""
Investigate recent deploys that may have caused this problem.
Main service: {context.get('service', 'not identified')}

Focus on:
- Deploys in the last 4 hours
- Temporal correlation with problem start
- Relevant changed files
""",
            
            "metrics": base + f"""
Analyze performance metrics related to this alert.
Service: {context.get('service', 'not identified')}
Cluster: {context.get('cluster', 'not identified')}

Focus on:
- Latency, throughput and error rate
- Resource usage (CPU, memory)
- Comparison with baseline
""",
            
            "logs": base + f"""
Investigate error logs and historical incidents related.
Service: {context.get('service', 'not identified')}
Partner ID: {context.get('partner_id', 'not identified')}

Focus on:
- Most frequent errors in the period
- Identifiable patterns
- Similar historical incidents
"""
        }
    
    def _execute_agents_parallel(self, contexts: dict) -> dict:
        """Executes sub-agents in parallel."""
        
        results = {}
        
        with ThreadPoolExecutor(max_workers=3) as executor:
            futures = {
                executor.submit(
                    self.agents[name].execute, 
                    context
                ): name 
                for name, context in contexts.items()
            }
            
            for future in as_completed(futures):
                name = futures[future]
                try:
                    results[name] = future.result()
                    self.total_cache_hits += results[name].get("cache_hits", 0)
                except Exception as e:
                    results[name] = {
                        "agent": name,
                        "analysis": f"Execution error: {str(e)}",
                        "error": True
                    }
        
        return results
    
    def _execute_agents_sequential(self, contexts: dict) -> dict:
        """Executes sub-agents sequentially."""
        
        results = {}
        
        for name, context in contexts.items():
            try:
                results[name] = self.agents[name].execute(context)
                self.total_cache_hits += results[name].get("cache_hits", 0)
            except Exception as e:
                results[name] = {
                    "agent": name,
                    "analysis": f"Execution error: {str(e)}",
                    "error": True
                }
        
        return results
    
    def _synthesize_report(self, alert: str, results: dict) -> str:
        """Synthesizes final report."""
        
        self.log("\n🧠 [Synthesizer] Generating final report...")
        
        # Demo mode - returns mock report
        if settings.demo_mode:
            return self._get_mock_report()
        
        # Build context for synthesizer
        analyses = "\n\n".join([
            f"=== {r['agent']} ===\n{r['analysis']}"
            for r in results.values()
        ])
        
        prompt = ChatPromptTemplate.from_messages([
            ("system", SYNTHESIZER_PROMPT.format(datetime=datetime.now().strftime("%Y-%m-%d %H:%M"))),
            ("human", """Original alert:
{alert}

---

Specialized agent analyses:

{analyses}

---

Synthesize the above analyses into an executive report.""")
        ])
        
        llm = get_llm()
        chain = prompt | llm | StrOutputParser()
        
        return chain.invoke({"alert": alert, "analyses": analyses})
    
    def _get_mock_report(self) -> str:
        """Returns mock report for demo mode."""
        
        return """🔍 ANOMALY ANALYSIS - {datetime}

**Alert:** 40% drop in confirmed transactions volume (payment-confirmation-service)

---

**HYPOTHESES (by probability):**

1. **[HIGH] Deploy v2.4.1 introduced performance regression**
   - Evidence:
     • Deploy at 14:15 by dev.carlos (coincides with problem start)
     • Changed files: ConfirmationService.java, OrderRepository.java
     • P99 latency rose from 450ms to 1250ms (+177%)
     • Database query exceeding timeout (35s)
     • Similar incident INC-2025-0892 had same cause (N+1 Query)
   - Suggested action: Immediate rollback to v2.4.0

2. **[MEDIUM] Degradation in partner integration (ID: 301)**
   - Evidence:
     • 47 occurrences of "Connection timeout after 30000ms"
     • Circuit breaker in half_open state (8 consecutive failures)
     • Partner success rate at 84.7%
   - Suggested action: Check partner status after rollback

3. **[LOW] Memory pressure in pods**
   - Evidence:
     • 2 pods with OOMKilled restart in last 12 min
   - Mitigating: Cluster resources normal (CPU 45%, Memory 61%)
   - Suggested action: Monitor after rollback

---

**CORRELATION:**
Deploy timing (14:15) coincides exactly with alert start. The OrderRepository.java change introduced a problematic query causing database timeouts. This generates high service latency → integration timeouts → circuit breaker opens. OOM restarts are consequence of slow request accumulation.

---

**IMMEDIATE RECOMMENDATION:**
→ Perform rollback to v2.4.0 and observe metrics for 5 minutes

---""".format(datetime=datetime.now().strftime("%Y-%m-%d %H:%M"))
    
    def _generate_pre_analysis_report(self, alert: str, incident: dict) -> str:
        """Generates report when pre-analysis finds match."""
        
        return f"""🔍 ANOMALY ANALYSIS - {datetime.now().strftime("%Y-%m-%d %H:%M")}

**Alert:** {alert.strip()[:100]}...

---

⚡ **QUICK RESOLUTION VIA PRE-ANALYSIS**

A very similar historical incident was found:

**Incident:** {incident.get('title', 'N/A')}
**Date:** {incident.get('date', 'N/A')}
**Similarity:** {incident.get('similarity_score', 0):.0%}

**Previous root cause:**
{incident.get('root_cause', 'N/A')}

**Applied resolution:**
{incident.get('resolution', 'N/A')}

**Resolution time:** {incident.get('resolution_time_minutes', 'N/A')} minutes

---

**RECOMMENDATION:**
→ Apply same resolution as previous incident

---

⏱️ Analysis time: < 1 second (vector pre-analysis)
💰 Cost: $0 (no LLM calls)
"""
    
    def investigate(self, alert: str) -> str:
        """
        Executes complete alert investigation.
        
        Returns:
            Synthesized final report
        """
        start = time.time()
        
        self.log(f"\n{'='*60}")
        self.log("🚨 ALERT RECEIVED")
        self.log(f"{'='*60}")
        self.log(alert)
        self.log(f"{'='*60}")
        
        # Connect services
        self._connect_services()
        
        # 1. Pre-analysis (vector search)
        match = self._pre_analysis(alert)
        
        if match:
            # Match found, return previous resolution
            report = self._generate_pre_analysis_report(alert, match)
            
            self.log(f"\n{'='*60}")
            self.log("📋 REPORT (via pre-analysis)")
            self.log(f"{'='*60}\n")
            
            # Save report
            filepath = report_service.save_report(alert, report, {
                "pre_analysis_match": True,
                "total_time": f"{time.time() - start:.2f}s"
            })
            self.log(f"\n💾 Report saved: {filepath}")
            
            return report
        
        # 2. Extract context
        self.log("\n📋 Extracting alert context...")
        context = self._extract_context(alert)
        
        # 3. Prepare context for each agent
        agent_contexts = self._prepare_agent_contexts(context)
        
        # 4. Execute sub-agents
        mode = "parallel" if self.parallel else "sequential"
        self.log(f"\n🔄 Executing sub-agents ({mode})...")
        
        if self.parallel:
            results = self._execute_agents_parallel(agent_contexts)
        else:
            results = self._execute_agents_sequential(agent_contexts)
        
        # 5. Synthesize report
        report = self._synthesize_report(alert, results)
        
        total_time = time.time() - start
        
        self.log(f"\n{'='*60}")
        self.log("📋 FINAL REPORT")
        self.log(f"{'='*60}\n")
        
        # 6. Save report
        filepath = report_service.save_report(alert, report, {
            "service": context.get("service"),
            "pre_analysis_match": False,
            "cache_hits": self.total_cache_hits,
            "llm_provider": settings.llm_provider.value,
            "total_time": f"{total_time:.2f}s",
            "agents": ["DeployAgent", "MetricsAgent", "LogsAgent"]
        })
        self.log(f"\n💾 Report saved: {filepath}")
        
        # Stats
        self.log(f"\n📊 Statistics:")
        self.log(f"   Cache hits: {self.total_cache_hits}")
        self.log(f"   Total time: {total_time:.2f}s")
        
        return report


# Example alerts
EXAMPLE_ALERTS = {
    "transaction_drop": """
[CRITICAL] 40% drop in confirmed transactions volume
Service: payment-confirmation-service
Start: 14:15 BRT
Environment: production
Cluster: k8s-prod-01
    """,
    
    "high_latency": """
[ALERT] P99 latency above threshold
Service: order-processing-api
Current value: 2.3s (threshold: 500ms)
Start: 10:42 BRT
Environment: production
    """,
    
    "partner_error": """
[ALERT] High error rate in integration
Partner: Partner Store (ID: 301)
Error rate: 15% (baseline: 0.5%)
Start: 16:30 BRT
Predominant error type: timeout
    """
}

# Backward compatibility with older constant name
ALERTAS_EXEMPLO = EXAMPLE_ALERTS
