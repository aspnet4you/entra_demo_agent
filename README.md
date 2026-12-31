# Strands Agent on Amazon Bedrock AgentCore Runtime

A Python AI agent built with the **Strands Agents SDK** (`strands-agents`) and **Amazon Bedrock AgentCore SDK** (`bedrock-agentcore`), deployed to **Amazon Bedrock AgentCore Runtime** via an S3 deployment package. It demonstrates inbound Microsoft Entra ID JWT validation, OAuth 2.0 On-Behalf-Of (OBO) token exchange via **AgentCore Identity**, and downstream tool execution through **AgentCore Gateway**.

---

## Architecture Overview

1. **Inbound Authentication (SPA -> AgentCore Runtime):** Validates incoming Microsoft Entra ID Bearer tokens via AgentCore Runtime's inbound JWT authorizer (`iss`, `aud`, and `azp` claim validation) and forwards the `Authorization` header via `requestHeaderAllowlist`.
2. **Delegated Identity Propagation (AgentCore Identity OBO):** Uses `@requires_access_token` (`auth_flow="ON_BEHALF_OF_TOKEN_EXCHANGE"`) to exchange the user's inbound token for downstream scopes:
   * **Microsoft Graph API:** Fetches the signed-in user's profile (`User.Read`) on their behalf.
   * **AgentCore Gateway / MCP Tools:** Exchanges the token for an MCP-scoped access token before connecting to downstream tools.
3. **Tool Orchestration (Strands Agent -> AgentCore Gateway):** Connects to an MCP server target (such as a serverless AWS Lambda Weather MCP server) exposed through Amazon Bedrock AgentCore Gateway.

---

## Repository Structure

Only the source and dependency manifest files are tracked in Git—third-party libraries bundled into the S3 deployment `.zip` are excluded:

```text
├── main.py             # Strands agent definition and BedrockAgentCoreApp entrypoint
├── requirements.txt    # Core Python dependencies (bedrock-agentcore, strands-agents)
├── .gitignore          # Excludes packaged dependencies, .zip archives, and .venv
└── README.md           # Setup, packaging, and deployment instructions
```

---

## Prerequisites & Configuration

Before deploying or running the agent, ensure the following are configured in your AWS and Microsoft Entra ID environments (and update any placeholder constants or environment variables in `main.py`):

* **Amazon Bedrock Model Access:** Enable access to your target foundation model (e.g., Anthropic Claude Haiku 4.5) in your AWS region.
* **AgentCore Runtime Inbound Authorizer:** Configure `customJWTAuthorizer` with your Microsoft Entra ID discovery URL (`https://microsoftonline.com<ENTRA_TENANT_ID>/v2.0/.well-known/openid-configuration`) and allowed audience/client ID rules.
* **AgentCore Identity OBO Provider:** Configure an OAuth2 credential provider (e.g., `entra-obo-provider`) for Microsoft Entra ID On-Behalf-Of token exchange, and grant `secretsmanager:GetSecretValue` to the AgentCore Runtime IAM execution role.
* **AgentCore Gateway Endpoint:** Update the Gateway MCP URL and target scopes in `main.py` (or pass them via runtime environment variables).

---

## Building & Updating the S3 Deployment Package

Because Amazon Bedrock AgentCore Runtime runs on Linux (`x86_64` / `arm64`), any `.zip` uploaded to S3 must contain Linux-compatible wheels alongside `main.py` at the root of the archive.

### Option A: Quick Update Using Existing Console `.zip`
If you already created the agent in the AWS Console:
1. Download the existing `.zip` bundle referenced in your AgentCore Runtime configuration from S3.
2. Unzip it locally, replace `main.py` with your updated file, and re-zip the **contents** of the folder (so `main.py` sits at the root of the `.zip`, not inside a subfolder).
3. Upload the updated `.zip` to S3 and update/re-sync your AgentCore Runtime configuration in the AWS Console.

### Option B: Build a Clean `.zip` from Scratch (Windows PowerShell)
To build a brand-new Linux `x86_64` deployment package on Windows without Docker:

```powershell
# 1. Create a clean staging directory
New-Item -ItemType Directory -Force -Path .\package

# 2. Install Linux-compatible wheels into .\package
python -m pip install -r requirements.txt `
  --target .\package `
  --platform manylinux2014_x86_64 `
  --implementation cp `
  --python-version 3.13 `
  --only-binary=:all:

# 3. Copy main.py into the root of .\package
Copy-Item .\main.py -Destination .\package\

# 4. Compress the contents of .\package into deployment.zip
Compress-Archive -Path .\package\* -DestinationPath .\deployment.zip -Force
```

*(Note: Match `--python-version` and `--platform` to the Python version and architecture—`x86_64` or `aarch64`—configured on your AgentCore Runtime).*

### Option C: Build a Clean `.zip` on Linux / AWS CloudShell

```bash
mkdir -p package
python3 -m pip install -r requirements.txt -t ./package
cp main.py ./package/
cd package && zip -r ../deployment.zip . && cd ..
```

Upload `deployment.zip` to your S3 bucket and point your **Amazon Bedrock AgentCore Runtime** code configuration to the new S3 object URI.
