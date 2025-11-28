"""
Base class for agents using LangChain.
Updated to work with LangChain 1.x (AgentExecutor was removed).
"""

from abc import ABC, abstractmethod
from typing import Any

from langchain_core.tools import Tool
from langgraph.prebuilt.chat_agent_executor import create_tool_calling_executor

from config import settings, get_llm
from services.cache_service import cache_service


class BaseAgent(ABC):
    """Base class for specialized sub-agents."""
    
    name: str = "BaseAgent"
    description: str = "Base agent"
    system_prompt: str = ""
    
    def __init__(self, verbose: bool = True):
        self.verbose = verbose
        self._llm = None
        self._tools: list[Tool] = []
        self._agent_executor = None
    
    def log(self, message: str):
        """Conditional logging."""
        if self.verbose:
            print(message)
    
    @abstractmethod
    def _get_tools(self) -> list[Tool]:
        """Returns agent's tool list. Implement in subclasses."""
        pass
    
    @abstractmethod
    def _get_mock_analysis(self, context: str) -> dict:
        """Returns mock analysis for demo mode. Implement in subclasses."""
        pass
    
    def _initialize_agent(self):
        """Initializes agent with LangChain / LangGraph executor."""
        if settings.demo_mode:
            return
        
        self._llm = get_llm()
        self._tools = self._get_tools()
        
        # LangChain 1.x ships the tool-calling executor in langgraph.prebuilt
        prompt = self.system_prompt or None
        self._agent_executor = create_tool_calling_executor(
            model=self._llm,
            tools=self._tools or [],
            prompt=prompt,
            debug=self.verbose,
        )
    
    def _extract_message_content(self, messages: list) -> str:
        """Gets text content from the last message returned by the agent."""
        if not messages:
            return ""
        
        last_msg = messages[-1]
        content = getattr(last_msg, "content", "")
        
        if isinstance(content, list):
            # Content blocks (e.g. tool calls)
            parts = []
            for block in content:
                if isinstance(block, dict) and "text" in block:
                    parts.append(block.get("text", ""))
                else:
                    parts.append(str(block))
            return "".join(parts)
        
        return content if isinstance(content, str) else str(content)
    
    def _execute_with_cache(self, tool_name: str, params: dict, fetch_fn) -> tuple[Any, bool]:
        """
        Executes tool with cache.
        Returns (result, cache_hit).
        """
        return cache_service.get_or_fetch(
            prefix=f"{self.name}:{tool_name}",
            params=params,
            fetch_fn=fetch_fn
        )
    
    def execute(self, context: str) -> dict:
        """
        Executes agent with provided context.
        
        Args:
            context: Relevant information for analysis
            
        Returns:
            dict with 'agent', 'analysis', 'collected_data', 'cache_hits'
        """
        self.log(f"\n🤖 [{self.name}] Starting analysis...")
        
        # Demo mode - returns mock analysis
        if settings.demo_mode:
            return self._get_mock_analysis(context)
        
        # Initialize agent if needed
        if self._agent_executor is None:
            self._initialize_agent()
        
        if self._agent_executor is None:
            return {
                "agent": self.name,
                "analysis": "Analysis error: LLM not configured.",
                "error": True,
            }
        
        try:
            # LangGraph executor expects a messages list
            state = self._agent_executor.invoke({
                "messages": [
                    {"role": "user", "content": context}
                ]
            })
            
            analysis = self._extract_message_content(state.get("messages", []))
            self.log("   ✓ Analysis completed")
            
            return {
                "agent": self.name,
                "analysis": analysis,
                "collected_data": [],
                "cache_hits": 0
            }
            
        except Exception as e:
            self.log(f"   ✗ Error: {e}")
            return {
                "agent": self.name,
                "analysis": f"Analysis error: {str(e)}",
                "error": True
            }
