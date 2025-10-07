"""
MCP Client for EKS Server Communication (Pure Async)
"""
import asyncio
from contextlib import AsyncExitStack
from typing import List, Dict, Any, Optional
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

class MCPClient:
    """
    MCP client for connecting to eks-mcp-server.
    
    Manages connection lifecycle and tool execution.
    """
    
    def __init__(self, cluster_name: str, aws_region: str, 
                 aws_profile: str, timeout: int = 60):
        self.cluster_name = cluster_name
        self.aws_region = aws_region
        self.aws_profile = aws_profile
        self.timeout = timeout
        self.session: Optional[ClientSession] = None
        self.exit_stack = AsyncExitStack()
        self.available_tools: List[Any] = []
    
    async def connect(self) -> bool:
        """Connect to MCP server"""
        try:
            server_params = StdioServerParameters(
                command="uvx",
                args=["awslabs.eks-mcp-server@latest", "--allow-sensitive-data-access"],
                env={
                    "FASTMCP_LOG_LEVEL": "ERROR",
                    "AWS_REGION": self.aws_region,
                    "AWS_PROFILE": self.aws_profile
                }
            )
            
            stdio_transport = await self.exit_stack.enter_async_context(
                stdio_client(server_params)
            )
            stdio, write = stdio_transport
            
            self.session = await self.exit_stack.enter_async_context(
                ClientSession(stdio, write)
            )
            
            await self.session.initialize()
            
            # Get available tools
            response = await self.session.list_tools()
            self.available_tools = response.tools
            
            return True
        except Exception as e:
            print(f"MCP connection failed: {e}")
            return False
    
    async def call_tool(self, tool_name: str, arguments: Dict[str, Any]) -> Dict[str, Any]:
        """Execute MCP tool"""
        if not self.session:
            raise RuntimeError("MCP session not connected")
        
        try:
            result = await asyncio.wait_for(
                self.session.call_tool(tool_name, arguments),
                timeout=self.timeout
            )
            
            return {
                "status": "success",
                "tool": tool_name,
                "result": result.content[0].text if result.content else "No data",
                "error": None
            }
        except asyncio.TimeoutError:
            return {
                "status": "timeout",
                "tool": tool_name,
                "result": None,
                "error": f"Tool execution timed out after {self.timeout}s"
            }
        except Exception as e:
            return {
                "status": "error",
                "tool": tool_name,
                "result": None,
                "error": str(e)
            }
    
    async def execute_tools_parallel(self, tool_calls: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Execute multiple tools in parallel"""
        tasks = [
            self.call_tool(call['name'], call['arguments'])
            for call in tool_calls
        ]
        
        results = await asyncio.gather(*tasks, return_exceptions=True)
        
        # Convert exceptions to error results
        processed_results = []
        for i, result in enumerate(results):
            if isinstance(result, Exception):
                processed_results.append({
                    "status": "error",
                    "tool": tool_calls[i]['name'],
                    "result": None,
                    "error": str(result)
                })
            else:
                processed_results.append(result)
        
        return processed_results
    
    def get_tool_schemas(self) -> List[Dict[str, Any]]:
        """Get tool schemas in OpenAI function calling format"""
        schemas = []
        for tool in self.available_tools:
            schema = {
                "type": "function",
                "function": {
                    "name": tool.name,
                    "description": tool.description or f"Execute {tool.name}",
                    "parameters": tool.inputSchema if hasattr(tool, 'inputSchema') else {
                        "type": "object",
                        "properties": {
                            "cluster_name": {
                                "type": "string",
                                "description": f"Cluster name (use: {self.cluster_name})"
                            }
                        },
                        "required": ["cluster_name"]
                    }
                }
            }
            schemas.append(schema)
        
        return schemas
    
    async def cleanup(self):
        """Close MCP connection"""
        try:
            await self.exit_stack.aclose()
        except Exception as e:
            print(f"MCP cleanup warning: {e}")
