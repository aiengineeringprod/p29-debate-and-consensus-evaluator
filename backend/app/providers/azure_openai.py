"""Azure OpenAI debater. Optional. Live Azure was not reachable in this build, so it is not verified live."""

import asyncio
import json
from typing import Any

import httpx

from ..errors import DependencyError
from .base import DebateRequest, DebateResult


class AzureOpenAIDebater:
    name = "azure-openai-debaters"

    def __init__(self, endpoint: str, deployment: str, api_version: str, api_key: str, timeout_seconds: float = 8.0):
        self.url = f"{endpoint.rstrip('/')}/openai/deployments/{deployment}/chat/completions"
        self.api_version = api_version
        self.api_key = api_key
        self.timeout_seconds = timeout_seconds

    async def _auth_headers(self) -> dict[str, str]:
        if self.api_key:
            return {"api-key": self.api_key}
        from azure.identity import DefaultAzureCredential

        token = await asyncio.to_thread(
            lambda: DefaultAzureCredential().get_token("https://cognitiveservices.azure.com/.default").token
        )
        return {"Authorization": f"Bearer {token}"}

    async def propose(self, scenario: dict[str, Any], request: DebateRequest) -> DebateResult:
        body = {
            "messages": [
                {"role": "system", "content": request.system_prompt},
                {"role": "user", "content": request.user_message},
            ],
            "response_format": {"type": "json_object"},
            "temperature": 0,
            "max_tokens": 300,
        }
        try:
            async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
                response = await client.post(
                    self.url,
                    params={"api-version": self.api_version},
                    json=body,
                    headers=await self._auth_headers(),
                )
                response.raise_for_status()
        except httpx.TimeoutException as exc:
            raise DependencyError("DEPENDENCY_TIMEOUT", "Model request timed out") from exc
        except (httpx.HTTPError, OSError) as exc:
            raise DependencyError("DEPENDENCY_UNAVAILABLE", "Model is unavailable") from exc
        data = response.json()
        usage = data.get("usage", {})
        try:
            proposal = json.loads(data["choices"][0]["message"]["content"])
        except (KeyError, IndexError, json.JSONDecodeError):
            proposal = None
        return DebateResult(
            proposal=proposal,
            tokens_in=int(usage.get("prompt_tokens", 0)),
            tokens_out=int(usage.get("completion_tokens", 0)),
        )
