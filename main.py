import json
import os
import traceback
import urllib.error
import urllib.request
from bedrock_agentcore import BedrockAgentCoreApp
from bedrock_agentcore.identity.auth import requires_access_token
from mcp.client.streamable_http import streamablehttp_client
from starlette.responses import JSONResponse
from starlette.routing import Route
from strands import Agent, tool
from strands.tools.mcp import MCPClient

GRAPH_HOST = os.environ.get("GRAPH_HOST", "https://graph.microsoft.com")
GRAPH_SCOPE = os.environ.get("GRAPH_SCOPE", "https://graph.microsoft.com/User.Read")
GRAPH_ME_ENDPOINT = os.environ.get("GRAPH_ME_ENDPOINT", "https://graph.microsoft.com/v1.0/me")

GATEWAY_URL = os.environ.get("GATEWAY_URL", "https://your_agentcore_gateway_id.gateway.bedrock-agentcore.us-east-1.amazonaws.com/mcp")
MCP_SCOPE = os.environ.get("MCP_SCOPE", "api://YOUR_BACKEND_CLIENT_ID/WeatherMCP.get_city_weather api://YOUR_BACKEND_CLIENT_ID/WeatherMCP.get_7_day_forecast").split()

SYSTEM_PROMPT = (
    "You are a helpful enterprise assistant authenticated via Microsoft Entra ID. "
    "When the user asks about their profile, identity, email, or account details, "
    "call the get_my_microsoft_profile tool. "
    "When the user asks about weather forecasts, alerts, or conditions, "
    "use the available weather tools."
)

app = BedrockAgentCoreApp()

@requires_access_token(
    provider_name="entra-obo-provider",
    auth_flow="ON_BEHALF_OF_TOKEN_EXCHANGE",
    scopes=MCP_SCOPE,
)
async def _get_mcp_obo_token(*, access_token: str) -> str:
    """Exchange the incoming SPA token for an MCP-scoped token via Entra OBO."""
    return access_token

@tool
async def get_my_microsoft_profile() -> dict:
    """Retrieve the signed-in user's Microsoft 365 profile (name, email, job title, department) via Microsoft Graph."""
    try:
        @requires_access_token(
            provider_name="entra-obo-provider",
            auth_flow="ON_BEHALF_OF_TOKEN_EXCHANGE",
            scopes=[GRAPH_SCOPE],
        )
        async def _fetch_graph_me(*, access_token: str) -> dict:
            req = urllib.request.Request(
                GRAPH_ME_ENDPOINT,
                headers={
                    "Authorization": f"Bearer {access_token}",
                    "Accept": "application/json",
                },
            )
            with urllib.request.urlopen(req, timeout=10) as resp:
                return json.loads(resp.read().decode("utf-8"))

        profile = await _fetch_graph_me()
        app.logger.info("Successfully retrieved Microsoft 365 profile via Graph OBO")
        return profile

    except urllib.error.HTTPError as exc:
        graph_err = exc.read().decode("utf-8", errors="replace")
        app.logger.error(f"Graph /me request failed ({exc.code}): {graph_err}")
        return {"error": "Unable to retrieve Microsoft 365 profile due to an upstream authorization or service error."}

    except Exception:
        app.logger.error(f"Graph OBO tool failed:\n{traceback.format_exc()}")
        return {"error": "An unexpected error occurred while retrieving your Microsoft 365 profile."}


@app.entrypoint
async def invoke(payload, context):
    """Your AI agent function"""
    user_message = payload.get(
        "prompt",
        "Hello! How can I help you today?",
    )

    # 1. Exchange the caller's inbound SPA JWT for an MCP-scoped token
    try:
        mcp_access_token = await _get_mcp_obo_token()
        app.logger.info("Successfully exchanged token for MCP Gateway access")
    except Exception:
        app.logger.error(f"MCP OBO token exchange failed:\n{traceback.format_exc()}")
        return {
            "error": "Authentication failed while exchanging token for downstream tool access.",
        }

    # 2. Connect to AgentCore Gateway and run the agent
    try:
        gateway_mcp_client = MCPClient(
            lambda: streamablehttp_client(
                url=GATEWAY_URL,
                headers={"Authorization": f"Bearer {mcp_access_token}"},
            )
        )

        app.logger.info("Invoking agent for incoming request")
        with gateway_mcp_client:
            weather_tools = gateway_mcp_client.list_tools_sync()
            agent = Agent(
                model="global.anthropic.claude-haiku-4-5-20251001-v1:0",
                system_prompt=SYSTEM_PROMPT,
                tools=[get_my_microsoft_profile, *weather_tools],
            )
            result = await agent.invoke_async(user_message)

        return {"result": result.message}

    except Exception:
        app.logger.error(f"Agent execution or MCP Gateway connection failed:\n{traceback.format_exc()}")
        return {
            "error": "Unable to process your request at this time. Please try again later.",
        }


async def warmup(request):
    """V2 build/validate warmup hook; load what sessions need here"""
    return JSONResponse({"status": "warm"})


app.router.routes.append(Route("/warmup", warmup, methods=["POST"]))

if __name__ == "__main__":
    app.run()