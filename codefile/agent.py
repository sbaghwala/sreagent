"""
LangGraph Agent Implementation (Async)
"""
import json
import time
from typing import TypedDict, Annotated, Sequence, Dict, Any, Optional, List
import operator
from langgraph.graph import StateGraph, END
from openai import OpenAI

from config import Config
from prompts import get_dynamic_system_prompt, get_tool_selection_prompt
from validation import validate_solution
from tracing import InvestigationTracer
from mcp_client import MCPClient

class InvestigationState(TypedDict):
    """State for investigation workflow"""
    request_id: str
    alert_data: Dict[str, Any]
    mcp_tools: List[Dict[str, Any]]
    selected_tools: List[Dict[str, Any]]
    tool_results: List[Dict[str, Any]]
    investigation_summary: str
    solution: Dict[str, Any]
    validation: Dict[str, Any]
    found_problematic_resource: bool
    events_contain_clear_errors: bool
    tools_called: List[str]
    tools_succeeded: List[str]
    is_generic_solution: bool
    messages: Annotated[Sequence[Dict], operator.add]

class K8sAgent:
    """
    Kubernetes SRE Agent using LangGraph and Tool Use pattern.
    
    Investigation flow:
    1. Tool selection (LLM decides which MCP tools to call)
    2. Tool execution (parallel)
    3. Solution generation (LLM analyzes results)
    4. Validation (system calculates confidence/risk)
    """
    
    def __init__(self, config: Config, tracer: Optional[InvestigationTracer] = None):
        self.config = config
        self.tracer = tracer
        self.openai_client = OpenAI(api_key=config.openai_api_key)
        self.mcp_client: Optional[MCPClient] = None
        self.workflow = self._build_workflow()
    
    async def initialize_mcp(self):
        """Initialize MCP connection"""
        self.mcp_client = MCPClient(
            cluster_name=self.config.eks_cluster_name,
            aws_region=self.config.aws_region,
            aws_profile=self.config.aws_profile,
            timeout=self.config.mcp_timeout
        )
        
        connected = await self.mcp_client.connect()
        if not connected:
            raise RuntimeError("Failed to connect to MCP server")
        
        if self.tracer:
            self.tracer.log_step("mcp_connection", {
                "status": "success",
                "cluster": self.config.eks_cluster_name,
                "tools_available": len(self.mcp_client.available_tools)
            })
    
    def _build_workflow(self) -> StateGraph:
        """Build LangGraph workflow"""
        workflow = StateGraph(InvestigationState)
        
        workflow.add_node("tool_selection", self.tool_selection_node)
        workflow.add_node("tool_execution", self.tool_execution_node)
        workflow.add_node("solution_generation", self.solution_generation_node)
        workflow.add_node("validate_solution", self.validation_node)  # Renamed to avoid conflict
        
        workflow.set_entry_point("tool_selection")
        workflow.add_edge("tool_selection", "tool_execution")
        workflow.add_edge("tool_execution", "solution_generation")
        workflow.add_edge("solution_generation", "validate_solution")  # Updated edge
        workflow.add_edge("validate_solution", END)  # Updated edge
        
        return workflow.compile()
    
    async def tool_selection_node(self, state: InvestigationState) -> Dict:
        """Node 1: LLM selects which MCP tools to call"""
        alert_data = state['alert_data']
        
        # Build dynamic system prompt based on alert characteristics
        system_prompt = get_dynamic_system_prompt(alert_data)
        
        # Get available tools
        tool_schemas = self.mcp_client.get_tool_schemas()
        
        # Build dynamic user message with alert-specific guidance
        user_message = get_tool_selection_prompt(alert_data)
        
        # LLM Call #1: Tool Selection
        start_time = time.time()
        response = self.openai_client.chat.completions.create(
            model=self.config.llm_model,
            temperature=self.config.llm_temperature,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_message}
            ],
            tools=tool_schemas,
            tool_choice="required"  # CRITICAL: Force tool selection
        )
        llm_latency = int((time.time() - start_time) * 1000)
        
        # Extract tool calls
        tool_calls = []
        if response.choices[0].message.tool_calls:
            for tool_call in response.choices[0].message.tool_calls:
                tool_calls.append({
                    "name": tool_call.function.name,
                    "arguments": json.loads(tool_call.function.arguments)
                })
        
        if self.tracer:
            self.tracer.log_step("tool_selection", {
                "llm_input": {
                    "system_prompt_length": len(system_prompt),
                    "user_message": user_message,
                    "available_tools": [t['function']['name'] for t in tool_schemas]
                },
                "llm_output": {
                    "selected_tools": tool_calls
                },
                "llm_latency_ms": llm_latency
            })
        
        return {
            "selected_tools": tool_calls,
            "mcp_tools": tool_schemas,
            "tools_called": [t['name'] for t in tool_calls],
            "messages": [{"role": "assistant", "content": f"Selected {len(tool_calls)} tools"}]
        }
    
    async def tool_execution_node(self, state: InvestigationState) -> Dict:
        """Node 2: Execute selected tools in parallel"""
        selected_tools = state['selected_tools']
        
        # Execute tools in parallel
        start_time = time.time()
        results = await self.mcp_client.execute_tools_parallel(selected_tools)
        execution_time = int((time.time() - start_time) * 1000)
        
        # Track successful tools
        tools_succeeded = [r['tool'] for r in results if r['status'] == 'success']
        
        # Analyze results for investigation state
        found_problematic_resource = False
        events_contain_clear_errors = False
        
        for result in results:
            if result['status'] == 'success' and result['result']:
                result_str = str(result['result']).lower()
                
                # Check for problematic states
                if any(state in result_str for state in [
                    'crashloopbackoff', 'imagepullbackoff', 'pending', 
                    'oomkilled', 'error', 'failed'
                ]):
                    found_problematic_resource = True
                
                # Check for clear error messages in events
                if 'event' in result['tool'].lower():
                    if any(err in result_str for err in [
                        'error', 'failed', 'timeout', 'unable', 'cannot'
                    ]):
                        events_contain_clear_errors = True
        
        if self.tracer:
            self.tracer.log_step("tool_execution", {
                "tools_executed": [
                    {
                        "tool": r['tool'],
                        "status": r['status'],
                        "result_preview": str(r['result'])[:200] if r['result'] else None,
                        "error": r['error']
                    }
                    for r in results
                ],
                "total_latency_ms": execution_time,
                "successful_tools": len(tools_succeeded),
                "failed_tools": len(results) - len(tools_succeeded)
            })
        
        return {
            "tool_results": results,
            "tools_succeeded": tools_succeeded,
            "found_problematic_resource": found_problematic_resource,
            "events_contain_clear_errors": events_contain_clear_errors,
            "messages": [{"role": "system", "content": f"Executed {len(results)} tools"}]
        }
    
    async def solution_generation_node(self, state: InvestigationState) -> Dict:
        """Node 3: LLM analyzes results and generates solution"""
        alert_data = state['alert_data']
        tool_results = state['tool_results']
        
        # Check if we have any useful data
        has_real_data = any(
            result['status'] == 'success' and result['result'] and len(str(result['result'])) > 50
            for result in tool_results
        )
        
        # Build context with investigation results
        investigation_context = f"""Alert: {alert_data.get('alarm_name')}
Metric: {alert_data.get('metric_name')}
Threshold breach: {alert_data.get('actual_value')} vs {alert_data.get('threshold')}

Investigation Results from Real Cluster Data:
"""
        
        if not tool_results or len(tool_results) == 0:
            investigation_context += "\n⚠️ NO TOOLS WERE EXECUTED - Cannot provide accurate solution without cluster data.\n"
        
        for result in tool_results:
            if result['status'] == 'success':
                investigation_context += f"\nTool: {result['tool']}\n"
                investigation_context += f"Result: {result['result'][:2000]}\n"
            else:
                investigation_context += f"\nTool: {result['tool']} - FAILED: {result['error']}\n"
        
        investigation_context += """

CRITICAL: Base your analysis ONLY on the investigation results above.
Provide your complete analysis and solution in JSON format."""
        
        # Build dynamic system prompt (includes anti-hallucination rules)
        system_prompt = get_dynamic_system_prompt(alert_data)
        
        # LLM Call #2: Solution Generation
        start_time = time.time()
        response = self.openai_client.chat.completions.create(
            model=self.config.llm_model,
            temperature=0.1,  # Lower temperature to reduce hallucination
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": investigation_context}
            ],
            response_format={"type": "json_object"}
        )
        llm_latency = int((time.time() - start_time) * 1000)
        
        # Parse solution
        solution_text = response.choices[0].message.content
        try:
            solution = json.loads(solution_text)
            
            # Post-process: Flag potential hallucinations
            if not has_real_data:
                solution['investigation_summary'] = f"⚠️ LIMITED DATA: {solution.get('investigation_summary', 'Investigation incomplete')} - Solution based on general knowledge, not real cluster data."
                solution['confidence'] = min(solution.get('confidence', 0.3), 0.3)  # Cap confidence
            
        except json.JSONDecodeError:
            solution = {
                "investigation_summary": "LLM response parsing failed",
                "root_cause": "Unable to parse LLM output",
                "solution_steps": ["Manual investigation required"],
                "remediation_type": "escalate_human",
                "estimated_time": "Unknown",
                "requires_human_approval": True
            }
        
        is_generic = "manual investigation" in solution.get('root_cause', '').lower()
        
        if self.tracer:
            self.tracer.log_step("solution_generation", {
                "llm_input": {
                    "investigation_context_length": len(investigation_context),
                    "tools_analyzed": len(tool_results),
                    "has_real_data": has_real_data
                },
                "llm_output": solution,
                "llm_latency_ms": llm_latency
            })
        
        return {
            "solution": solution,
            "is_generic_solution": is_generic,
            "messages": [{"role": "assistant", "content": "Solution generated"}]
        }
    
    async def validation_node(self, state: InvestigationState) -> Dict:
        """Node 4: Validate solution and calculate metrics"""
        solution = state['solution']
        
        # Build investigation state for confidence calculation
        investigation_state = {
            'found_problematic_resource': state.get('found_problematic_resource', False),
            'events_contain_clear_errors': state.get('events_contain_clear_errors', False),
            'tools_called': state.get('tools_called', []),
            'tools_succeeded': state.get('tools_succeeded', []),
            'is_generic_solution': state.get('is_generic_solution', False),
            'similar_past_alert_found': False
        }
        
        # Validate solution
        validation_result = validate_solution(solution, investigation_state)
        
        if self.tracer:
            self.tracer.log_step("validation", {
                "calculated_confidence": validation_result.confidence,
                "confidence_reasoning": validation_result.confidence_reasoning,
                "calculated_risk": validation_result.risk_level,
                "risk_reasoning": validation_result.risk_reasoning,
                "requires_approval": validation_result.requires_approval,
                "warnings": validation_result.warnings
            })
        
        return {
            "validation": {
                "confidence": validation_result.confidence,
                "confidence_reasoning": validation_result.confidence_reasoning,
                "risk_level": validation_result.risk_level,
                "risk_reasoning": validation_result.risk_reasoning,
                "requires_approval": validation_result.requires_approval,
                "warnings": validation_result.warnings,
                "safe": validation_result.safe
            },
            "messages": [{"role": "system", "content": "Validation complete"}]
        }
    
    async def investigate(self, alert_data: Dict[str, Any], request_id: str) -> Dict[str, Any]:
        """Main investigation method"""
        # Initialize state
        initial_state = {
            "request_id": request_id,
            "alert_data": alert_data,
            "mcp_tools": [],
            "selected_tools": [],
            "tool_results": [],
            "investigation_summary": "",
            "solution": {},
            "validation": {},
            "found_problematic_resource": False,
            "events_contain_clear_errors": False,
            "tools_called": [],
            "tools_succeeded": [],
            "is_generic_solution": False,
            "messages": []
        }
        
        # Log alert received
        if self.tracer:
            self.tracer.log_step("alert_received", {"alert_data": alert_data})
        
        # Run workflow with thread isolation
        config = {"configurable": {"thread_id": f"alert-{request_id}"}}
        
        try:
            final_state = await self.workflow.ainvoke(initial_state, config=config)
            
            return {
                "success": True,
                "solution": final_state['solution'],
                "validation": final_state['validation'],
                "tool_results": final_state['tool_results']
            }
        except Exception as e:
            if self.tracer:
                self.tracer.log_step("error", {"error": str(e), "error_type": type(e).__name__})
            
            return {
                "success": False,
                "error": str(e),
                "solution": {
                    "investigation_summary": f"Investigation failed: {str(e)}",
                    "root_cause": "System error during investigation",
                    "solution_steps": ["Manual investigation required"],
                    "remediation_type": "escalate_human"
                },
                "validation": {
                    "confidence": 0.0,
                    "risk_level": "UNKNOWN",
                    "requires_approval": True
                }
            }
    
    async def cleanup(self):
        """Cleanup resources"""
        if self.mcp_client:
            await self.mcp_client.cleanup()
