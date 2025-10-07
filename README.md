# SRE Agent - Complete Deployment Guide

Production-ready Kubernetes incident response agent using LangGraph, MCP, and GPT-4 with dynamic prompt system.

## Features

✅ **LangGraph Workflow** - State machine with request isolation  
✅ **Dynamic Prompt System** - Context-aware prompts based on alert type and dimensions  
✅ **CloudWatch Dimension Extraction** - Identifies exact pods/namespaces from alert metadata  
✅ **Tool Use Pattern** - LLM selects MCP tools intelligently (2 LLM calls, 15-30s response time)  
✅ **Anti-Hallucination Guards** - Prevents LLM from inventing fake resources  
✅ **Rich Slack Notifications** - Formatted blocks with AI analysis  
✅ **Investigation Tracing** - Complete decision logs with tool results  
✅ **System-Calculated Metrics** - Confidence and risk based on heuristics  
✅ **K8s Expertise** - Recognizes CrashLoopBackOff, OOMKilled, Pending, Network issues  
✅ **SNS Integration** - Handles CloudWatch alerts via SNS with subscription confirmation  

---

## Architecture

### Request Flow

```
CloudWatch Alarm → SNS Topic → Flask Webhook (/webhook)
                                      ↓
                    Parse SNS + Extract Dimensions (Pod, Namespace, etc.)
                                      ↓
                              K8sAgent (LangGraph)
                                      ↓
                    ┌─────────────────┴─────────────────┐
                    ↓                                   ↓
         1. Tool Selection                   2. Tool Execution
            (LLM decides which                  (MCP calls K8s)
             MCP tools to call)                  Parallel execution
                    ↓                                   ↓
         Uses dynamic prompt based         Returns real cluster data
         on alert type & dimensions        (pods, logs, events)
                    ↓                                   ↓
                    └─────────────────┬─────────────────┘
                                      ↓
                         3. Solution Generation (LLM analyzes)
                                      ↓
                         4. Validation (Risk assessment)
                                      ↓
                           Slack Notification + Trace Save
```

### Key Innovation: Dynamic Prompt System

The agent adapts its behavior based on **alert type** and **CloudWatch dimensions**:

**Alert Arrives:**
```json
{
  "AlarmName": "Pod-CrashLoopBackOff",
  "Trigger": {
    "MetricName": "pod_number_of_container_restarts",
    "Dimensions": [
      {"Name": "PodName", "Value": "api-server-abc"},
      {"Name": "Namespace", "Value": "production"},
      {"Name": "ClusterName", "Value": "eks-prod"}
    ]
  }
}
```

**Agent Automatically:**
1. Categorizes as "pod_restarts" alert
2. Extracts dimensions: pod_name, namespace, cluster
3. Builds custom prompt: "Investigate THIS specific pod: api-server-abc in production namespace"
4. Recommends tools: "Call get_pod_logs(pod_name='api-server-abc', namespace='production')"
5. Includes pod restart investigation example
6. Adds anti-hallucination rules: "Don't invent pod names"

**Result:** Agent investigates the EXACT pod causing the issue, not random pods.

---

## Prerequisites

1. **Python 3.11+**
```bash
python3 --version
```

2. **AWS Access**
```bash
aws configure
kubectl get nodes  # Verify EKS access
```

3. **Slack Bot Token**
- Create Slack app at https://api.slack.com/apps
- Add scopes: `chat:write`, `chat:write.public`
- Install to workspace
- Copy Bot User OAuth Token (starts with `xoxb-`)
- Invite bot to channel: `/invite @SRE Agent` in `#eks-alerts`

4. **OpenAI API Key**
- Get from https://platform.openai.com/api-keys

---

## Quick Start

### 1. Setup Environment

```bash
# Clone repository
cd ~/sre-agent

# Create virtual environment
python3.11 -m venv venv
source venv/bin/activate

# Install dependencies
pip install -r requirements.txt

# Configure
cp .env.example .env
nano .env  # Add your credentials
```

### 2. Run Agent

```bash
# Activate virtual environment
source venv/bin/activate

# Run agent
python3.11 main.py
```

**Expected Output:**
```
================================================================================
SRE Agent - LangGraph Implementation
================================================================================
Cluster: eks-mcp-poc
Region: us-west-2
Investigation Tracing: Enabled
LangSmith: Disabled
Slack Channel: #eks-alerts
Webhook Port: 5000
================================================================================
 * Running on http://0.0.0.0:5000
```

### 3. Test Examples

**Example 1: Simple Test Alert**
```bash
curl -X POST http://localhost:5000/webhook \
  -H "Content-Type: application/json" \
  -d '{
    "alarm_name": "Test-Alert",
    "cluster_name": "eks-mcp-poc",
    "metric_name": "pod_cpu_utilization",
    "threshold": 80,
    "actual_value": 95,
    "old_state": "OK",
    "new_state": "ALARM",
    "reason": "CPU threshold exceeded"
  }'
```

**Example 2: Pod Restart Alert (with Dimensions)**
```bash
curl -X POST http://localhost:5000/webhook \
  -H "Content-Type: text/plain" \
  -d '{
    "Type": "Notification",
    "Message": "{\"AlarmName\":\"Pod-CrashLoopBackOff\",\"AlarmDescription\":\"Pod restarting frequently\",\"NewStateValue\":\"ALARM\",\"OldStateValue\":\"OK\",\"NewStateReason\":\"Threshold Crossed: 1 datapoint [5.0] was greater than threshold (2.0)\",\"StateChangeTime\":\"2025-10-07T20:26:25.979+0000\",\"Trigger\":{\"MetricName\":\"pod_number_of_container_restarts\",\"Threshold\":2.0,\"Dimensions\":[{\"Name\":\"PodName\",\"Value\":\"api-server-abc\"},{\"Name\":\"Namespace\",\"Value\":\"production\"},{\"Name\":\"ClusterName\",\"Value\":\"eks-mcp-poc\"}]},\"AlarmArn\":\"arn:aws:cloudwatch:us-west-2:123456789:alarm:Pod-CrashLoopBackOff\"}"
  }'
```

**Example 3: Pod Pending Alert**
```bash
curl -X POST http://localhost:5000/webhook \
  -H "Content-Type: text/plain" \
  -d '{
    "Type": "Notification",
    "Message": "{\"AlarmName\":\"Pod-Pending-Too-Long\",\"AlarmDescription\":\"Pod stuck in pending state\",\"NewStateValue\":\"ALARM\",\"Trigger\":{\"MetricName\":\"pod_status_pending\",\"Threshold\":1.0,\"Dimensions\":[{\"Name\":\"PodName\",\"Value\":\"worker-xyz\"},{\"Name\":\"Namespace\",\"Value\":\"batch-jobs\"},{\"Name\":\"ClusterName\",\"Value\":\"eks-mcp-poc\"}]}}"
  }'
```

**Example 4: Node CPU Alert**
```bash
curl -X POST http://localhost:5000/webhook \
  -H "Content-Type: application/json" \
  -d '{
    "alarm_name": "Node-High-CPU",
    "cluster_name": "eks-mcp-poc",
    "metric_name": "node_cpu_utilization",
    "threshold": 80,
    "actual_value": 92.5,
    "old_state": "OK",
    "new_state": "ALARM",
    "reason": "Node CPU exceeds threshold",
    "dimensions": {
      "node_name": "ip-10-0-1-45.us-west-2.compute.internal",
      "cluster_name": "eks-mcp-poc"
    }
  }'
```

**Example 5: Network Alert**
```bash
curl -X POST http://localhost:5000/webhook \
  -H "Content-Type: application/json" \
  -d '{
    "alarm_name": "High-Network-Traffic",
    "cluster_name": "eks-mcp-poc",
    "metric_name": "pod_network_rx_bytes",
    "threshold": 1000000,
    "actual_value": 2500000,
    "old_state": "OK",
    "new_state": "ALARM",
    "dimensions": {
      "pod_name": "nginx-ingress-xyz",
      "namespace": "ingress-nginx",
      "cluster_name": "eks-mcp-poc"
    }
  }'
```

### 4. View Results

**Check Slack:**
- Notification appears in your configured channel
- Includes investigation summary, root cause, solution steps

**Check Trace Files:**
```bash
# View latest investigation
ls -t logs/investigations/ | head -1 | xargs -I {} cat logs/investigations/{} | jq .

# View tool selection
jq '.tool_selection.llm_output.selected_tools' logs/investigations/alert-*.json

# View solution
jq '.solution_generation.llm_output' logs/investigations/alert-*.json
```

**Check Logs:**
```bash
# View main logs
tail -f logs/sre-agent.log

# Filter for specific request
grep "f0706df3" logs/sre-agent.log
```

---

## Python Files Overview

| File | Lines | Purpose |
|------|-------|---------|
| **main.py** | ~500 | Flask server, SNS webhook handler, CloudWatch parsing, dimension extraction, Slack notifications |
| **agent.py** | ~350 | LangGraph workflow implementation (tool selection → execution → solution → validation nodes) |
| **mcp_client.py** | ~150 | MCP server connection manager, tool execution (async wrapper for MCP SDK) |
| **prompts.py** | ~600 | Dynamic prompt system with alert-specific strategies, tool selection guides, investigation examples |
| **config.py** | ~150 | Configuration management, environment variable loading, validation |
| **validation.py** | ~200 | Confidence scoring, risk assessment, approval requirements (heuristics-based) |
| **tracing.py** | ~100 | Investigation trace logger, JSON file generation for debugging |

### Detailed File Descriptions

**main.py**
- **SNS Integration**: Handles CloudWatch alerts via SNS (subscription confirmation, message parsing)
- **Dimension Extraction**: Parses CloudWatch alarm dimensions (PodName, Namespace, ClusterName, etc.)
- **Alert Routing**: Receives webhook, extracts alert data, passes to agent
- **Slack Formatting**: Rich block-based notifications with analysis, solutions, rollback plans
- **Flask Server**: Health check endpoint, webhook endpoint, async wrapper with asyncio.run()

**agent.py**
- **LangGraph Workflow**: 4-node state machine (tool_selection → tool_execution → solution_generation → validate_solution)
- **Tool Selection Node**: LLM decides which MCP tools to call based on dynamic prompt
- **Tool Execution Node**: Executes selected tools in parallel, analyzes results for problematic states
- **Solution Generation Node**: LLM analyzes tool results, generates root cause and solution
- **Validation Node**: Calculates confidence score and risk level using heuristics
- **Anti-Hallucination**: Checks for real data, flags insufficient information, caps confidence

**mcp_client.py**
- **MCP Connection**: Manages lifecycle of connection to eks-mcp-server (uvx subprocess)
- **Tool Discovery**: Fetches available tools from MCP server at startup
- **Tool Execution**: Async wrapper for calling MCP tools (get_pod_logs, get_k8s_events, etc.)
- **Parallel Execution**: Runs multiple MCP tools concurrently with asyncio.gather
- **Error Handling**: Timeout handling, exception conversion to error results
- **Schema Generation**: Converts MCP tool schemas to OpenAI function calling format

**prompts.py**
- **Dynamic Prompt Builder**: Constructs prompts based on alert type and dimensions
- **Alert Categorization**: Maps metric names to investigation strategies (pod_restarts, pod_pending, high_cpu_memory, network_issues, node_issues)
- **Tool Selection Strategies**: Alert-specific guidance on which tools to call and why
- **Investigation Examples**: Shows successful investigations for each alert category
- **Anti-Hallucination Rules**: Explicit instructions to prevent LLM from inventing resources
- **Dimension Injection**: Injects exact pod names, namespaces into prompts and tool recommendations

**config.py**
- **Environment Loading**: Reads from .env file using python-dotenv
- **Configuration Class**: Typed dataclass with all agent settings
- **Validation**: Checks required variables, validates formats, returns error list
- **Defaults**: Sensible defaults for optional settings (ports, timeouts, log levels)
- **Type Safety**: Ensures correct types for all configuration values

**validation.py**
- **Confidence Scoring**: Rule-based confidence calculation (0.0-1.0) based on investigation quality
- **Factors Considered**: Found problematic resources, clear error messages, tool success rate, generic vs specific solution, past alert similarity
- **Risk Assessment**: Categorizes solutions as SAFE, MEDIUM, HIGH_RISK based on commands
- **Approval Logic**: Determines if human approval needed based on risk level and confidence
- **Warning Generation**: Flags potential issues (destructive operations, low confidence, failed tools)

**tracing.py**
- **Step Logging**: Records each investigation phase with timestamp and duration
- **JSON Export**: Saves complete trace as structured JSON file
- **Request Isolation**: One trace file per alert using unique request ID
- **Debug Support**: Enables post-mortem analysis of agent decisions
- **Performance Tracking**: Records LLM latencies, tool execution times

---

## Running in Production

For production deployment on EC2, run as background service:

```bash
# Install screen or tmux
sudo yum install -y screen

# Start in screen session
screen -S sre-agent
source venv/bin/activate
python3.11 main.py

# Detach: Ctrl+A, then D
# Reattach: screen -r sre-agent
```

**Or use nohup:**
```bash
nohup python3.11 main.py > logs/agent.out 2>&1 &

# View logs
tail -f logs/agent.out

# Stop
pkill -f "python3.11 main.py"
```

---

### 1. Prepare EC2 Instance

**Instance requirements:**
- Type: t3.medium or larger (need memory for LLM calls)
- OS: Amazon Linux 2023 or Ubuntu 22.04 LTS
- IAM Role with:
  - EKS cluster read access (`eks:DescribeCluster`)
  - CloudWatch read access (`cloudwatch:GetMetricData`, `logs:GetLogEvents`)
- Security Group: 
  - Allow inbound on port 5000 from SNS service IPs
  - Or use Application Load Balancer

### 2. SSH to Instance

```bash
ssh -i your-key.pem ec2-user@your-instance-ip
```

### 3. Upload Files

```bash
# On your local machine
scp -i your-key.pem *.py .env requirements.txt ec2-user@your-instance-ip:~/sre-agent/
```

### 4. Install on EC2

```bash
# On EC2 instance
cd ~/sre-agent

# Install system dependencies
sudo yum install -y python3.11 python3.11-pip git

# Create virtual environment
python3.11 -m venv venv
source venv/bin/activate

# Install Python packages
pip install --upgrade pip
pip install -r requirements.txt

# Create log directories
mkdir -p logs/investigations

# Test configuration
python -c "from config import Config; c = Config.from_env(); print('Config OK' if not c.validate() else c.validate())"
```

### 5. Create Systemd Service

```bash
sudo nano /etc/systemd/system/sre-agent.service
```

**Service file:**
```ini
[Unit]
Description=SRE Agent - K8s Incident Response
After=network.target

[Service]
Type=simple
User=ec2-user
WorkingDirectory=/home/ec2-user/sre-agent
Environment="PATH=/home/ec2-user/sre-agent/venv/bin:/usr/local/bin:/usr/bin:/bin"
ExecStart=/home/ec2-user/sre-agent/venv/bin/python main.py
Restart=always
RestartSec=10
StandardOutput=journal
StandardError=journal

[Install]
WantedBy=multi-user.target
```

**Enable and start:**
```bash
sudo systemctl daemon-reload
sudo systemctl enable sre-agent
sudo systemctl start sre-agent
sudo systemctl status sre-agent
```

### 6. Setup CloudWatch SNS Integration

**Step 1: Create SNS Topic**
```bash
aws sns create-topic --name eks-alerts --region us-west-2
```

**Step 2: Subscribe HTTP Endpoint**
```bash
aws sns subscribe \
  --topic-arn arn:aws:sns:us-west-2:YOUR-ACCOUNT:eks-alerts \
  --protocol http \
  --notification-endpoint http://YOUR-EC2-IP:5000/webhook
```

**Step 3: Confirm Subscription**
- Agent automatically confirms subscriptions
- Check logs: `sudo journalctl -u sre-agent -f`
- Look for: "SNS subscription confirmed"

**Step 4: Update CloudWatch Alarms**
```bash
# Example: Update existing alarm
aws cloudwatch put-metric-alarm \
  --alarm-name Pod-CrashLoopBackOff \
  --alarm-actions arn:aws:sns:us-west-2:YOUR-ACCOUNT:eks-alerts \
  --metric-name pod_number_of_container_restarts \
  --namespace ContainerInsights \
  --statistic Sum \
  --period 300 \
  --threshold 2 \
  --comparison-operator GreaterThanThreshold \
  --dimensions Name=ClusterName,Value=eks-prod Name=Namespace,Value=production
```

**Important:** CloudWatch alarm dimensions MUST include:
- `ClusterName` - Required
- `Namespace` - Recommended for pod alerts
- `PodName` - Recommended for specific pod alerts
- `NodeName` - For node alerts
- `ServiceName` - For service alerts

---

## File Structure

```
sre-agent/
├── main.py                 # Flask server + SNS parsing + dimension extraction
├── agent.py                # LangGraph workflow (tool selection → execution → solution → validation)
├── mcp_client.py           # MCP server connection manager
├── prompts.py              # Dynamic prompt system (NEW - alert-specific strategies)
├── config.py               # Configuration management with validation
├── validation.py           # Confidence/risk calculation heuristics
├── tracing.py              # Investigation trace logger
├── requirements.txt        # Python dependencies
├── .env                    # Your secrets (DO NOT COMMIT)
├── .env.example            # Template
├── logs/
│   ├── sre-agent.log      # Application logs
│   └── investigations/     # Trace files (one per alert)
└── README.md               # This file
```

---

## Dynamic Prompt System (prompts.py)

### How It Works

The agent builds **customized prompts** for each alert based on:

1. **Alert Type** (derived from metric name)
   - Pod restarts/crashes
   - Pod pending/scheduling
   - High CPU/Memory
   - Network issues
   - Node problems

2. **Alert Dimensions** (from CloudWatch)
   - Exact pod name, namespace, cluster
   - Injected into tool recommendations

3. **Investigation Strategy** (alert-specific)
   - Which tools to call first
   - What evidence to look for
   - Common patterns for that alert type

4. **Examples** (relevant to alert type)
   - Shows successful investigation for similar issue

### Example: Pod Restart Alert

**Input:**
```python
alert_data = {
    'metric_name': 'pod_number_of_container_restarts',
    'dimensions': {
        'pod_name': 'api-server-abc',
        'namespace': 'production',
        'cluster_name': 'eks-prod'
    }
}
```

**Generated Prompt Includes:**
```
INVESTIGATION STRATEGY FOR POD RESTART ALERTS:

**Alert Dimensions Provide**: PodName=api-server-abc, Namespace=production

**Your Investigation Path**:
1. FIRST - Get pod logs:
   Tool: get_pod_logs
   Arguments: pod_name="api-server-abc", namespace="production"
   Purpose: Find application errors, crashes, OOM kills

2. THEN - Get cluster events:
   Tool: get_k8s_events
   Arguments: namespace="production"
   Purpose: Find "Back-off restarting failed container"

EXAMPLE: [Shows successful pod restart investigation]

ANTI-HALLUCINATION RULES:
- NEVER invent pod names not found in tool results
- ONLY reference api-server-abc (the actual pod from dimensions)
```

### Alert Categories

| Metric Pattern | Category | Strategy |
|----------------|----------|----------|
| `*restart*`, `*crash*` | `pod_restarts` | get_pod_logs → get_k8s_events → check pod config |
| `*pending*` | `pod_pending` | get_k8s_events → list nodes → check affinity |
| `*cpu*`, `*memory*` | `high_cpu_memory` | get_cloudwatch_metrics → get_pod_logs → check HPA |
| `*network*`, `*bytes*` | `network_issues` | get_k8s_events → list services → check VPC |
| `*node*` | `node_issues` | list nodes → get_k8s_events → get_eks_insights |

### Adding New Alert Types

To support new alert types, edit `prompts.py`:

```python
TOOL_SELECTION_STRATEGIES['database_issues'] = """
INVESTIGATION STRATEGY FOR DATABASE ALERTS:
1. FIRST - Check connection pool...
2. THEN - Review slow queries...
"""

INVESTIGATION_EXAMPLES['database_issues'] = """
EXAMPLE: Good Database Investigation...
"""
```

---

## Investigation Tracing

### Location

```
logs/investigations/
```

### File Format

```
alert-{request_id}-{timestamp}.json
```

**Example:**
```
alert-f0706df3-20251006-200650.json
```

### Trace Contents

```json
{
  "mcp_connection": {
    "status": "success",
    "cluster": "eks-prod",
    "tools_available": 16
  },
  
  "alert_received": {
    "alert_data": {
      "alarm_name": "Pod-CrashLoopBackOff",
      "metric_name": "pod_number_of_container_restarts",
      "dimensions": {
        "pod_name": "api-server-abc",
        "namespace": "production",
        "cluster_name": "eks-prod"
      }
    }
  },
  
  "tool_selection": {
    "llm_input": {
      "available_tools": ["get_pod_logs", "get_k8s_events", ...],
      "user_message": "Investigate PodName=api-server-abc..."
    },
    "llm_output": {
      "selected_tools": [
        {"name": "get_pod_logs", "arguments": {"pod_name": "api-server-abc", "namespace": "production"}},
        {"name": "get_k8s_events", "arguments": {"namespace": "production"}}
      ]
    },
    "llm_latency_ms": 10153
  },
  
  "tool_execution": {
    "tools_executed": [
      {
        "tool": "get_pod_logs",
        "status": "success",
        "result_preview": "Error: Cannot connect to database..."
      },
      {
        "tool": "get_k8s_events",
        "status": "success",
        "result_preview": "Back-off restarting failed container..."
      }
    ],
    "total_latency_ms": 5234,
    "successful_tools": 2,
    "failed_tools": 0
  },
  
  "solution_generation": {
    "llm_output": {
      "investigation_summary": "Pod api-server-abc crashing due to database connection failure",
      "root_cause": "DATABASE_URL environment variable misconfigured",
      "solution_steps": [
        "1. Check database service: kubectl get svc -n production",
        "2. Verify connection string: kubectl get secret db-creds -o yaml",
        "3. Update deployment with correct DATABASE_URL"
      ],
      "confidence": 0.9,
      "estimated_time": "5-10 minutes"
    },
    "llm_latency_ms": 12025
  },
  
  "validation": {
    "calculated_confidence": 0.9,
    "confidence_reasoning": "Specific error found in pod logs, clear root cause",
    "calculated_risk": "SAFE",
    "requires_approval": false
  }
}
```

### Viewing Traces

```bash
# List all traces
ls -lh logs/investigations/

# View latest trace (pretty-printed)
ls -t logs/investigations/ | head -1 | xargs -I {} cat logs/investigations/{} | jq .

# View specific trace
cat logs/investigations/alert-f0706df3-*.json | jq .

# Search for tools called
jq '.tool_selection.llm_output.selected_tools' logs/investigations/*.json

# Find high-confidence solutions
jq 'select(.validation.calculated_confidence > 0.8) | {alarm: .alert_received.alert_data.alarm_name, confidence: .validation.calculated_confidence}' logs/investigations/*.json
```

---

## Configuration Reference

### Required Variables

| Variable | Example | Description |
|----------|---------|-------------|
| `OPENAI_API_KEY` | `sk-proj-...` | OpenAI API key for GPT-4 |
| `SLACK_BOT_TOKEN` | `xoxb-...` | Slack bot OAuth token |
| `EKS_CLUSTER_NAME` | `eks-prod` | Your EKS cluster name |
| `AWS_REGION` | `us-west-2` | AWS region |
| `AWS_PROFILE` | `default` | AWS profile (if using credentials file) |

### Optional Variables

| Variable | Default | Description |
|----------|---------|-------------|
| `SLACK_CHANNEL` | `#eks-alerts` | Slack channel for notifications |
| `WEBHOOK_PORT` | `5000` | Flask server port |
| `LLM_MODEL` | `gpt-4-turbo-preview` | OpenAI model (use gpt-4o for faster/cheaper) |
| `LLM_TEMPERATURE` | `0.3` | LLM temperature (0.1-0.3 for consistency) |
| `ENABLE_INVESTIGATION_TRACE` | `true` | Enable/disable trace logging |
| `TRACE_LOG_DIRECTORY` | `logs/investigations/` | Trace file location |
| `LOG_DIRECTORY` | `logs` | Main log directory |
| `LOG_LEVEL` | `INFO` | Logging level (DEBUG, INFO, WARNING, ERROR) |
| `USE_LANGSMITH` | `false` | Enable LangSmith tracing (dev only) |
| `MCP_TIMEOUT` | `60` | MCP tool timeout (seconds) |

---

## Slack Notification Format

The agent sends rich Slack messages with:

**Header:** [ALERT] EKS Alert with AI Analysis

**Alert Details:**
- **Cluster:** eks-prod
- **Region:** us-west-2
- **Metric:** pod_number_of_container_restarts
- **State:** OK -> ALARM
- **Threshold:** 2.0
- **Actual:** 5.0

**AI Analysis:**
- **[INVESTIGATION] AI Investigation Summary**  
  Pod api-server-abc in production namespace crashing due to database connection failure. Pod logs show "Error: Cannot connect to DATABASE_URL".

- **[ROOT CAUSE] Root Cause Analysis**  
  DATABASE_URL environment variable in api-server-abc deployment is misconfigured, pointing to incorrect database service endpoint.

- **Confidence:** 90.0%
- **Risk Level:** SAFE
- **Est. Time:** 5-10 minutes
- **Analysis Time:** 18.3s

**[SOLUTION] Recommended Solution Steps:**
```
1. Check database service: kubectl get svc postgres -n production
2. Verify connection string: kubectl get secret db-creds -n production -o yaml
3. Update deployment: kubectl set env deployment/api-server DATABASE_URL=postgres://...
4. Monitor pod restart: kubectl get pod api-server-abc -n production -w
```

**[ROLLBACK] Rollback Plan:**  
If config change causes issues: `kubectl rollout undo deployment/api-server -n production`

**[PREVENTION] Preventive Measures:**  
Validate environment variables in CI/CD. Add connection health check to pod readiness probe.

**[DETAILS] Alert Details:**  
Reason: Threshold Crossed: 1 datapoint [5.0] was greater than threshold (2.0)  
Time: 2025-10-07T01:55:25.977+0000  
Request ID: 505cf169

**[Button: View in AWS Console]**

---

## Anti-Hallucination Features

### Problem We Solved

LLMs tend to hallucinate (invent) resources when investigation data is incomplete:
- ❌ Made-up pod names: `frontend-abc`, `affinity-pending-pod`
- ❌ Wrong namespaces: Investigates `default` instead of actual namespace
- ❌ Generic solutions: Not specific to actual cluster state

### Our Solution

**1. Dimension Extraction**
- Parses CloudWatch alarm dimensions
- Extracts EXACT pod name, namespace, cluster
- Passes to LLM: "Investigate THIS specific pod"

**2. Dynamic Prompts**
- Injects exact resource names into prompt
- "Call get_pod_logs(pod_name='api-server-abc', namespace='production')"
- LLM can't hallucinate when told exactly what to investigate

**3. Tool Selection Enforcement**
- `tool
