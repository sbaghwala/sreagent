"""
Investigation Trace Logger
"""
import json
import time
from datetime import datetime
from pathlib import Path
from typing import Dict, Any, Optional

class InvestigationTracer:
    """
    Complete investigation trace logger.
    
    Captures every step of investigation for debugging and analysis.
    Can be enabled/disabled via configuration.
    """
    
    def __init__(self, alert_id: str, enabled: bool = True, 
                 log_directory: str = "/var/log/sre-agent/investigations/"):
        self.alert_id = alert_id
        self.enabled = enabled
        self.log_directory = log_directory
        self.trace = {}
        self.start_time = time.time()
        
        if self.enabled:
            # Ensure directory exists
            Path(log_directory).mkdir(parents=True, exist_ok=True)
    
    def log_step(self, step_name: str, data: Dict[str, Any]):
        """Log a step in the investigation"""
        if not self.enabled:
            return
        
        self.trace[step_name] = {
            **data,
            "timestamp": datetime.utcnow().isoformat() + "Z",
            "elapsed_ms": int((time.time() - self.start_time) * 1000)
        }
    
    def save(self) -> Optional[str]:
        """Save trace to JSON file"""
        if not self.enabled:
            return None
        
        timestamp = datetime.now().strftime('%Y%m%d-%H%M%S')
        filename = f"alert-{self.alert_id}-{timestamp}.json"
        filepath = Path(self.log_directory) / filename
        
        try:
            with open(filepath, 'w') as f:
                json.dump(self.trace, f, indent=2)
            return str(filepath)
        except Exception as e:
            print(f"Failed to save investigation trace: {e}")
            return None
    
    def get_summary(self) -> Dict[str, Any]:
        """Get investigation summary"""
        return {
            "alert_id": self.alert_id,
            "total_time_ms": int((time.time() - self.start_time) * 1000),
            "steps_logged": len(self.trace),
            "enabled": self.enabled
        }
