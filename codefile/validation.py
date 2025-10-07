"""
Command Validation and Confidence/Risk Calculation
"""
import re
from typing import Dict, Any, List
from dataclasses import dataclass

@dataclass
class ValidationResult:
    """Result of solution validation"""
    safe: bool
    confidence: float
    risk_level: str
    confidence_reasoning: str
    risk_reasoning: str
    warnings: List[str]
    requires_approval: bool

def calculate_confidence(investigation_state: Dict[str, Any]) -> tuple[float, str]:
    """
    Calculate confidence score based on investigation quality.
    Returns (confidence_score, reasoning)
    """
    confidence = 0.5  # Base confidence
    reasons = []
    
    # Check if we found the problematic resource
    if investigation_state.get('found_problematic_resource'):
        confidence += 0.2
        reasons.append("identified specific problematic resource")
    
    # Check if events show clear error messages
    if investigation_state.get('events_contain_clear_errors'):
        confidence += 0.15
        reasons.append("events contain clear error messages")
    
    # Check if all required tools succeeded
    tools_called = investigation_state.get('tools_called', [])
    tools_succeeded = investigation_state.get('tools_succeeded', [])
    if tools_called and len(tools_called) == len(tools_succeeded):
        confidence += 0.05
        reasons.append("all investigation tools succeeded")
    
    # Penalize if tools failed
    if len(tools_called) > len(tools_succeeded):
        confidence -= 0.2
        reasons.append("some investigation tools failed")
    
    # Penalize if solution is generic fallback
    if investigation_state.get('is_generic_solution'):
        confidence -= 0.1
        reasons.append("solution is generic fallback")
    
    # Check if we have similar past successful resolution (Phase 2 - episodic memory)
    if investigation_state.get('similar_past_alert_found'):
        confidence += 0.1
        reasons.append("similar past alert successfully resolved")
    
    # Clamp to valid range
    confidence = max(0.1, min(1.0, confidence))
    
    reasoning = f"Confidence {confidence:.2f} based on: " + ", ".join(reasons)
    return confidence, reasoning

def calculate_risk_level(solution_steps: List[str]) -> tuple[str, str]:
    """
    Calculate risk level based on actual commands in solution.
    Returns (risk_level, reasoning)
    """
    risk_keywords = {
        'HIGH_RISK': [
            r'delete\s+(deployment|statefulset|namespace|service|pvc)',
            r'scale\s+.*--replicas=0',
            r'rm\s+-rf',
            r'kubectl\s+delete\s+(deployment|sts|ns|svc|pvc)',
        ],
        'MEDIUM': [
            r'restart',
            r'scale\s+',
            r'patch\s+',
            r'edit\s+',
            r'rollout\s+undo',
            r'set\s+resources',
        ],
        'SAFE': [
            r'\bget\b',
            r'\bdescribe\b',
            r'\blogs\b',
            r'\btop\b',
            r'\bexplain\b',
            r'rollout\s+status',
            r'api-resources',
        ]
    }
    
    # Check all steps
    for step in solution_steps:
        step_lower = step.lower()
        
        # Check HIGH_RISK patterns first
        for pattern in risk_keywords['HIGH_RISK']:
            if re.search(pattern, step_lower):
                return 'HIGH_RISK', f"Contains high-risk operation: {pattern}"
        
        # Check MEDIUM patterns
        for pattern in risk_keywords['MEDIUM']:
            if re.search(pattern, step_lower):
                # Continue checking - might find HIGH_RISK later
                pass
    
    # If we found MEDIUM operations and no HIGH_RISK
    for step in solution_steps:
        step_lower = step.lower()
        for pattern in risk_keywords['MEDIUM']:
            if re.search(pattern, step_lower):
                return 'MEDIUM', "Contains state-changing operations that are reversible"
    
    # Only SAFE operations found
    return 'SAFE', "All operations are read-only or self-healing"

def check_forbidden_commands(solution_steps: List[str]) -> List[str]:
    """Check for absolutely forbidden command patterns"""
    forbidden_patterns = [
        (r'delete\s+namespace', "Namespace deletion is forbidden"),
        (r'delete\s+pvc', "PVC deletion risks data loss"),
        (r'rm\s+-rf', "Destructive bash commands forbidden"),
        (r'scale\s+.*--replicas=0\b', "Scaling to zero replicas causes outage"),
        (r'kube-system', "Operations on kube-system namespace forbidden"),
    ]
    
    warnings = []
    for step in solution_steps:
        step_lower = step.lower()
        for pattern, message in forbidden_patterns:
            if re.search(pattern, step_lower):
                warnings.append(f"{message}: {step}")
    
    return warnings

def validate_solution(solution: Dict[str, Any], 
                     investigation_state: Dict[str, Any]) -> ValidationResult:
    """
    Validate solution and calculate metrics.
    
    This is the main validation layer that:
    1. Calculates system-based confidence (not LLM self-assessment)
    2. Calculates risk based on actual commands
    3. Checks for forbidden operations
    """
    solution_steps = solution.get('solution_steps', [])
    
    # Calculate confidence
    confidence, confidence_reasoning = calculate_confidence(investigation_state)
    
    # Calculate risk
    risk_level, risk_reasoning = calculate_risk_level(solution_steps)
    
    # Check for forbidden commands
    warnings = check_forbidden_commands(solution_steps)
    
    # Determine if safe to proceed
    safe = len(warnings) == 0 and risk_level != 'HIGH_RISK'
    
    # Determine if requires approval
    requires_approval = risk_level in ['MEDIUM', 'HIGH_RISK'] or not safe
    
    return ValidationResult(
        safe=safe,
        confidence=confidence,
        risk_level=risk_level,
        confidence_reasoning=confidence_reasoning,
        risk_reasoning=risk_reasoning,
        warnings=warnings,
        requires_approval=requires_approval
    )
