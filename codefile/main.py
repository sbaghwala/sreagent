# -*- coding: utf-8 -*-
"""
Flask Server and Main Application with Slack Notifications
"""
import os
import json
import asyncio
import logging
import hashlib
import time
import requests
import re
from datetime import datetime
from pathlib import Path
from flask import Flask, request, jsonify

from config import Config
from agent import K8sAgent
from tracing import InvestigationTracer

# CloudWatch SNS Parsing Functions
def extract_all_dimensions(trigger_data):
    """Extract ALL dimensions from CloudWatch alarm trigger"""
    try:
        dimensions_dict = {}
        dimensions = trigger_data.get('Dimensions', [])
        
        for dimension in dimensions:
            # Handle both formats: {name: X, value: Y} and {Name: X, Value: Y}
            name = dimension.get('name') or dimension.get('Name')
            value = dimension.get('value') or dimension.get('Value')
            
            if name and value:
                # Normalize to lowercase with underscores
                normalized_name = name.lower().replace('-', '_')
                dimensions_dict[normalized_name] = value
        
        return {
            'cluster_name': dimensions_dict.get('clustername'),
            'namespace': dimensions_dict.get('namespace'),
            'pod_name': dimensions_dict.get('podname'),
            'service_name': dimensions_dict.get('servicename'),
            'node_name': dimensions_dict.get('nodename'),
            'deployment_name': dimensions_dict.get('deploymentname')
        }
    except Exception as e:
        logging.error(f"Error extracting dimensions: {e}")
        return {}

def extract_cluster_from_dimensions(trigger_data):
    """Extract cluster name from CloudWatch alarm trigger dimensions"""
    all_dims = extract_all_dimensions(trigger_data)
    return all_dims.get('cluster_name')

def extract_actual_value(reason_text):
    """Extract actual value from NewStateReason text"""
    try:
        # Look for pattern like "1 datapoint [43.62411906325745 (23/09/25 20:39:00)]"
        match = re.search(r'datapoint \[([^\s]+)', reason_text)
        if match:
            return match.group(1)
        return None
    except Exception as e:
        logging.error(f"Error extracting actual value: {e}")
        return None

def parse_cloudwatch_alarm_from_sns(sns_payload):
    """Parse CloudWatch alarm from SNS notification"""
    try:
        # Handle subscription confirmation
        if sns_payload.get('Type') == 'SubscriptionConfirmation':
            return {
                'type': 'subscription_confirmation',
                'subscribe_url': sns_payload.get('SubscribeURL')
            }
        
        # Handle notification
        if sns_payload.get('Type') == 'Notification':
            message_content = sns_payload.get('Message', '')
            
            if not message_content:
                return None
            
            # Try parsing as JSON (real CloudWatch format)
            try:
                alarm_json = json.loads(message_content)
                
                # Extract from CloudWatch JSON format
                trigger = alarm_json.get('Trigger', {})
                cluster_name = extract_cluster_from_dimensions(trigger)
                
                return {
                    'type': 'cloudwatch_alarm',
                    'alarm_name': alarm_json.get('AlarmName'),
                    'alarm_description': alarm_json.get('AlarmDescription'),
                    'new_state': alarm_json.get('NewStateValue'),
                    'old_state': alarm_json.get('OldStateValue'),
                    'reason': alarm_json.get('NewStateReason'),
                    'timestamp': alarm_json.get('StateChangeTime'),
                    'cluster_name': cluster_name,
                    'metric_name': trigger.get('MetricName'),
                    'threshold': str(trigger.get('Threshold', '')),
                    'actual_value': extract_actual_value(alarm_json.get('NewStateReason', '')),
                    'alarm_arn': alarm_json.get('AlarmArn')
                }
            except json.JSONDecodeError:
                # Message is plain text - parse as text
                return parse_text_format(message_content)
        
        return None
    except Exception as e:
        logging.error(f"Error parsing CloudWatch alarm: {e}")
        return None

def parse_text_format(message_text):
    """Parse text format CloudWatch alarm (for testing)"""
    try:
        # Extract alarm name
        alarm_name_match = re.search(r'Alarm "([^"]+)"', message_text)
        alarm_name = alarm_name_match.group(1) if alarm_name_match else 'Unknown'
        
        # Extract state change
        state_match = re.search(r'State Change:\s*(\w+)\s*->\s*(\w+)', message_text)
        if state_match:
            old_state = state_match.group(1).strip()
            new_state = state_match.group(2).strip()
        else:
            old_state = 'Unknown'
            new_state = 'ALARM'
        
        # Extract reason
        reason_match = re.search(r'Reason for State Change:\s*([^\n]+)', message_text)
        reason = reason_match.group(1).strip() if reason_match else 'No reason provided'
        
        # Extract cluster name
        cluster_match = re.search(r'ClusterName\s*=\s*([^\]]+)', message_text)
        cluster_name = cluster_match.group(1).strip() if cluster_match else None
        
        return {
            'type': 'cloudwatch_alarm',
            'alarm_name': alarm_name,
            'alarm_description': 'CloudWatch Alarm',
            'new_state': new_state,
            'old_state': old_state,
            'reason': reason,
            'timestamp': datetime.utcnow().isoformat(),
            'metric_name': 'Unknown',
            'cluster_name': cluster_name,
            'threshold': None,
            'actual_value': None,
            'alarm_arn': None
        }
    except Exception as e:
        logging.error(f"Error parsing text format: {e}")
        return None

# Setup logging
def setup_logging(config: Config):
    """Setup application logging"""
    Path(config.log_directory).mkdir(parents=True, exist_ok=True)
    
    logging.basicConfig(
        level=getattr(logging, config.log_level),
        format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
        handlers=[
            logging.FileHandler(f"{config.log_directory}/sre-agent.log"),
            logging.StreamHandler()
        ]
    )
    return logging.getLogger('sre_agent')

# Load configuration
config = Config.from_env()
logger = setup_logging(config)

# Validate configuration
config_errors = config.validate()
if config_errors:
    logger.error("Configuration errors:")
    for error in config_errors:
        logger.error(f"  - {error}")
    exit(1)

# Setup LangSmith if enabled
if config.use_langsmith:
    os.environ["LANGCHAIN_TRACING_V2"] = "true"
    os.environ["LANGCHAIN_API_KEY"] = config.langsmith_api_key
    logger.info("LangSmith tracing enabled")

# Flask app
app = Flask(__name__)

def send_slack_notification(alert_data: dict, solution: dict, validation: dict, 
                           request_id: str, processing_time: float) -> bool:
    """
    Send enriched Slack notification with formatted blocks.
    """
    if not config.slack_bot_token or config.slack_bot_token == 'xoxb-your-token-here':
        logger.warning(f"[{request_id}] Slack not configured, skipping notification")
        return False
    
    try:
        # Extract data
        alarm_name = alert_data.get('alarm_name', 'Unknown Alert')
        cluster_name = alert_data.get('cluster_name', 'Unknown')
        metric_name = alert_data.get('metric_name', 'Unknown')
        threshold = alert_data.get('threshold', 'N/A')
        actual_value = alert_data.get('actual_value', 'N/A')
        old_state = alert_data.get('old_state', 'Unknown')
        new_state = alert_data.get('new_state', 'ALARM')
        
        # Build Slack blocks
        blocks = [
            {
                'type': 'header',
                'text': {
                    'type': 'plain_text',
                    'text': '[ALERT] EKS Alert with AI Analysis'
                }
            },
            {
                'type': 'section',
                'text': {
                    'type': 'mrkdwn',
                    'text': f'*{alarm_name}*\n{alert_data.get("alarm_description", "Cluster alert triggered")}'
                }
            },
            {
                'type': 'section',
                'fields': [
                    {'type': 'mrkdwn', 'text': f'*Cluster:*\n{cluster_name}'},
                    {'type': 'mrkdwn', 'text': f'*Region:*\n{config.aws_region}'},
                    {'type': 'mrkdwn', 'text': f'*Metric:*\n{metric_name}'},
                    {'type': 'mrkdwn', 'text': f'*State:*\n{old_state} -> {new_state}'},
                    {'type': 'mrkdwn', 'text': f'*Threshold:*\n{threshold}'},
                    {'type': 'mrkdwn', 'text': f'*Actual:*\n{actual_value}'}
                ]
            }
        ]
        
        # Add AI Analysis section
        investigation_summary = solution.get('investigation_summary', 'No summary available')
        root_cause = solution.get('root_cause', 'Unknown cause')
        confidence = validation.get('confidence', 0.0)
        risk_level = validation.get('risk_level', 'UNKNOWN')
        estimated_time = solution.get('estimated_time', 'Unknown')
        
        blocks.extend([
            {
                'type': 'divider'
            },
            {
                'type': 'section',
                'text': {
                    'type': 'mrkdwn',
                    'text': f'*[INVESTIGATION] AI Investigation Summary*\n{investigation_summary}'
                }
            },
            {
                'type': 'section',
                'text': {
                    'type': 'mrkdwn',
                    'text': f'*[ROOT CAUSE] Root Cause Analysis*\n{root_cause}'
                }
            },
            {
                'type': 'section',
                'fields': [
                    {'type': 'mrkdwn', 'text': f'*Confidence:*\n{confidence:.1%}'},
                    {'type': 'mrkdwn', 'text': f'*Risk Level:*\n{risk_level}'},
                    {'type': 'mrkdwn', 'text': f'*Est. Time:*\n{estimated_time}'},
                    {'type': 'mrkdwn', 'text': f'*Analysis Time:*\n{processing_time:.1f}s'}
                ]
            }
        ])
        
        # Add solution steps
        solution_steps = solution.get('solution_steps', [])
        if solution_steps:
            steps_text = '\n'.join(solution_steps)
            blocks.append({
                'type': 'section',
                'text': {
                    'type': 'mrkdwn',
                    'text': f'*[SOLUTION] Recommended Solution Steps*\n```{steps_text}```'
                }
            })
        
        # Add rollback plan if present
        rollback_plan = solution.get('rollback_plan')
        if rollback_plan:
            blocks.append({
                'type': 'section',
                'text': {
                    'type': 'mrkdwn',
                    'text': f'*[ROLLBACK] Rollback Plan*\n{rollback_plan}'
                }
            })
        
        # Add preventive measures if present
        preventive_measures = solution.get('preventive_measures')
        if preventive_measures:
            blocks.append({
                'type': 'section',
                'text': {
                    'type': 'mrkdwn',
                    'text': f'*[PREVENTION] Preventive Measures*\n{preventive_measures}'
                }
            })
        
        # Add alert details
        reason = alert_data.get('reason', 'No reason provided')
        timestamp = alert_data.get('timestamp', datetime.utcnow().isoformat())
        
        blocks.extend([
            {
                'type': 'divider'
            },
            {
                'type': 'section',
                'text': {
                    'type': 'mrkdwn',
                    'text': f'*[DETAILS] Alert Details*\n*Reason:* {reason}\n*Time:* {timestamp}\n*Request ID:* {request_id}'
                }
            }
        ])
        
        # Add AWS Console link if alarm_arn present
        alarm_arn = alert_data.get('alarm_arn')
        if alarm_arn:
            try:
                alarm_name_from_arn = alarm_arn.split(':alarm:')[-1]
                console_url = f"https://{config.aws_region}.console.aws.amazon.com/cloudwatch/deeplink.js?region={config.aws_region}#alarmsV2:alarm/{alarm_name_from_arn}"
                
                blocks.append({
                    'type': 'actions',
                    'elements': [
                        {
                            'type': 'button',
                            'text': {'type': 'plain_text', 'text': 'View in AWS Console'},
                            'url': console_url,
                            'style': 'primary'
                        }
                    ]
                })
            except:
                pass
        
        # Build message
        message = {
            'channel': config.slack_channel,
            'text': f'EKS Alert: {alarm_name}',
            'blocks': blocks
        }
        
        # Send to Slack
        response = requests.post(
            'https://slack.com/api/chat.postMessage',
            headers={
                'Authorization': f'Bearer {config.slack_bot_token}',
                'Content-Type': 'application/json'
            },
            json=message,
            timeout=10
        )
        
        if response.status_code == 200:
            result = response.json()
            if result.get('ok'):
                logger.info(f"[{request_id}] Slack notification sent successfully")
                return True
            else:
                logger.error(f"[{request_id}] Slack API error: {result.get('error')}")
                return False
        else:
            logger.error(f"[{request_id}] Slack HTTP error: {response.status_code}")
            return False
            
    except Exception as e:
        logger.error(f"[{request_id}] Slack notification error: {e}")
        return False

@app.route('/health', methods=['GET'])
def health_check():
    """Health check endpoint"""
    return jsonify({
        "status": "healthy",
        "timestamp": datetime.utcnow().isoformat(),
        "service": "sre-agent-langgraph",
        "cluster": config.eks_cluster_name,
        "tracing_enabled": config.enable_investigation_trace
    }), 200

@app.route('/webhook', methods=['POST'])
def handle_alert_webhook():
    """Main webhook endpoint for alerts - WITH CloudWatch SNS PARSING"""
    request_id = hashlib.md5(
        f"{datetime.now().isoformat()}-{request.remote_addr}".encode()
    ).hexdigest()[:8]
    
    start_time = time.time()
    logger.info(f"[{request_id}] Alert received from {request.remote_addr}")
    
    try:
        # Get raw data
        raw_data = request.get_data(as_text=True)
        logger.info(f"[{request_id}] Content-Type: {request.content_type}")
        logger.debug(f"[{request_id}] Raw data: {raw_data[:500]}")
        
        # Parse SNS payload
        try:
            sns_payload = json.loads(raw_data)
        except json.JSONDecodeError as e:
            logger.error(f"[{request_id}] JSON decode error: {e}")
            return jsonify({
                "status": "error",
                "message": "Invalid JSON payload",
                "request_id": request_id
            }), 400
        
        # Parse CloudWatch alarm from SNS
        alert_data = parse_cloudwatch_alarm_from_sns(sns_payload)
        
        if not alert_data:
            logger.error(f"[{request_id}] Failed to parse CloudWatch alarm")
            return jsonify({
                "status": "error",
                "message": "Failed to parse CloudWatch alarm",
                "request_id": request_id
            }), 400
        
        # Handle subscription confirmation
        if alert_data.get('type') == 'subscription_confirmation':
            logger.info(f"[{request_id}] SNS subscription confirmation received")
            subscribe_url = alert_data.get('subscribe_url')
            if subscribe_url:
                requests.get(subscribe_url)
                logger.info(f"[{request_id}] SNS subscription confirmed")
            return jsonify({"status": "subscription_confirmed"}), 200
        
        # Handle CloudWatch alarm
        if alert_data.get('type') != 'cloudwatch_alarm':
            return jsonify({
                "status": "error",
                "message": f"Unknown alert type: {alert_data.get('type')}",
                "request_id": request_id
            }), 400
        
        # Use EKS cluster name from config if not in alert
        if not alert_data.get('cluster_name'):
            alert_data['cluster_name'] = config.eks_cluster_name
            logger.info(f"[{request_id}] Using configured cluster: {config.eks_cluster_name}")
        
        logger.info(f"[{request_id}] Alert: {alert_data.get('alarm_name')} for cluster {alert_data.get('cluster_name')}")
        
        # Initialize tracer
        tracer = InvestigationTracer(
            alert_id=request_id,
            enabled=config.enable_investigation_trace,
            log_directory=config.trace_log_directory
        )
        
        # CRITICAL: Define async investigation function
        async def run_investigation():
            """Async investigation wrapper"""
            agent = K8sAgent(config=config, tracer=tracer)
            
            # Initialize MCP
            await agent.initialize_mcp()
            
            # Run investigation
            result = await agent.investigate(alert_data, request_id)
            
            # Cleanup
            await agent.cleanup()
            
            return result
        
        # CRITICAL: Run async work with asyncio.run()
        logger.info(f"[{request_id}] Starting async investigation")
        result = asyncio.run(run_investigation())
        
        # Calculate processing time
        processing_time = time.time() - start_time
        
        # Save trace
        if tracer.enabled:
            trace_file = tracer.save()
            logger.info(f"[{request_id}] Investigation trace saved: {trace_file}")
        
        # Send to Slack
        send_slack_notification(
            alert_data=alert_data,
            solution=result['solution'],
            validation=result['validation'],
            request_id=request_id,
            processing_time=processing_time
        )
        
        return jsonify({
            "status": "success" if result['success'] else "error",
            "request_id": request_id,
            "alarm_name": alert_data.get('alarm_name'),
            "cluster_name": alert_data.get('cluster_name'),
            "solution": result['solution'],
            "confidence": result['validation'].get('confidence'),
            "risk_level": result['validation'].get('risk_level'),
            "requires_approval": result['validation'].get('requires_approval'),
            "processing_time": processing_time
        }), 200
        
    except Exception as e:
        logger.error(f"[{request_id}] Error: {str(e)}", exc_info=True)
        return jsonify({
            "status": "error",
            "message": str(e),
            "request_id": request_id
        }), 500

if __name__ == '__main__':
    logger.info("=" * 80)
    logger.info("SRE Agent - LangGraph Implementation")
    logger.info("=" * 80)
    logger.info(f"Cluster: {config.eks_cluster_name}")
    logger.info(f"Region: {config.aws_region}")
    logger.info(f"Investigation Tracing: {'Enabled' if config.enable_investigation_trace else 'Disabled'}")
    logger.info(f"LangSmith: {'Enabled' if config.use_langsmith else 'Disabled'}")
    logger.info(f"Slack Channel: {config.slack_channel}")
    logger.info(f"Webhook Port: {config.webhook_port}")
    logger.info(f"Trace Directory: {config.trace_log_directory}")
    logger.info("=" * 80)
    
    app.run(
        host='0.0.0.0',
        port=config.webhook_port,
        debug=False
    )
