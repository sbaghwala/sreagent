"""
Configuration Management for SRE Agent
"""
import os
from dataclasses import dataclass
from typing import Optional
from dotenv import load_dotenv  # ADD THIS LINE

load_dotenv()  # ADD THIS LINE

@dataclass
class Config:
    """Application configuration"""
    
    # LLM Configuration
    openai_api_key: str
    llm_model: str = "gpt-4-turbo-preview"
    llm_temperature: float = 0.3
    
    # MCP Configuration
    eks_cluster_name: str = "production-cluster"
    aws_region: str = "us-west-2"
    aws_profile: str = "default"
    mcp_timeout: int = 60
    
    # Server Configuration
    webhook_port: int = 5000
    
    # Slack Configuration
    slack_bot_token: Optional[str] = None
    slack_channel: str = "#eks-alerts"
    
    # Tracing Configuration
    enable_investigation_trace: bool = True
    trace_log_directory: str = "/var/log/sre-agent/investigations/"
    use_langsmith: bool = False
    langsmith_api_key: Optional[str] = None
    
    # Memory Configuration (Phase 2)
    enable_episodic_memory: bool = False
    vector_db_url: Optional[str] = None
    
    # Logging
    log_directory: str = "/var/log/sre-agent/"
    log_level: str = "INFO"
    
    @classmethod
    def from_env(cls):
        """Load configuration from environment variables"""
        return cls(
            openai_api_key=os.getenv('OPENAI_API_KEY', ''),
            llm_model=os.getenv('LLM_MODEL', 'gpt-4-turbo-preview'),
            llm_temperature=float(os.getenv('LLM_TEMPERATURE', '0.3')),
            
            eks_cluster_name=os.getenv('EKS_CLUSTER_NAME', 'production-cluster'),
            aws_region=os.getenv('AWS_REGION', 'us-west-2'),
            aws_profile=os.getenv('AWS_PROFILE', 'default'),
            mcp_timeout=int(os.getenv('MCP_TIMEOUT', '60')),
            
            webhook_port=int(os.getenv('WEBHOOK_PORT', '5000')),
            
            slack_bot_token=os.getenv('SLACK_BOT_TOKEN'),
            slack_channel=os.getenv('SLACK_CHANNEL', '#eks-alerts'),
            
            enable_investigation_trace=os.getenv('ENABLE_INVESTIGATION_TRACE', 'true').lower() == 'true',
            trace_log_directory=os.getenv('TRACE_LOG_DIRECTORY', '/var/log/sre-agent/investigations/'),
            use_langsmith=os.getenv('USE_LANGSMITH', 'false').lower() == 'true',
            langsmith_api_key=os.getenv('LANGSMITH_API_KEY'),
            
            enable_episodic_memory=os.getenv('ENABLE_EPISODIC_MEMORY', 'false').lower() == 'true',
            vector_db_url=os.getenv('VECTOR_DB_URL'),
            
            log_directory=os.getenv('LOG_DIRECTORY', '/var/log/sre-agent/'),
            log_level=os.getenv('LOG_LEVEL', 'INFO')
        )
    
    def validate(self) -> list[str]:
        """Validate configuration and return list of errors"""
        errors = []
        
        if not self.openai_api_key:
            errors.append("OPENAI_API_KEY is required")
        
        if not self.slack_bot_token:
            errors.append("SLACK_BOT_TOKEN is required for notifications")
        
        if self.use_langsmith and not self.langsmith_api_key:
            errors.append("LANGSMITH_API_KEY required when USE_LANGSMITH=true")
        
        if self.enable_episodic_memory and not self.vector_db_url:
            errors.append("VECTOR_DB_URL required when ENABLE_EPISODIC_MEMORY=true")
        
        return errors
