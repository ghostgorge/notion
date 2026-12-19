"""大模型接入层。

第一阶段只预留接口：业务代码只依赖 LLMProvider 协议，默认实现对接 OpenAI 兼容的
/chat/completions 接口（vLLM、Ollama、Xinference、LocalAI 等内网部署方案都支持）。
接入其他协议时，新增一个 Provider 实现并在 get_provider() 中注册即可。
"""

import json
from collections.abc import AsyncIterator
from typing import Protocol

import httpx

from .config import get_settings


class LLMError(RuntimeError):
    pass


class LLMProvider(Protocol):
    model: str

    async def chat(self, messages: list[dict]) -> str: ...
    def stream_chat(self, messages: list[dict]) -> AsyncIterator[str]: ...


class OpenAICompatibleProvider:
    def __init__(self, base_url: str, api_key: str, model: str, timeout: float):
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.timeout = timeout
        self.headers = {"Content-Type": "application/json"}
        if api_key:
            self.headers["Authorization"] = f"Bearer {api_key}"

    def _body(self, messages: list[dict], stream: bool) -> dict:
        return {"model": self.model, "messages": messages, "stream": stream}

    async def chat(self, messages: list[dict]) -> str:
        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                resp = await client.post(
                    f"{self.base_url}/chat/completions", headers=self.headers, json=self._body(messages, False)
                )
                resp.raise_for_status()
                return resp.json()["choices"][0]["message"]["content"]
        except (httpx.HTTPError, KeyError, IndexError, ValueError) as exc:
            raise LLMError(f"大模型服务调用失败：{exc}") from exc

    async def stream_chat(self, messages: list[dict]) -> AsyncIterator[str]:
        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                async with client.stream(
                    "POST", f"{self.base_url}/chat/completions", headers=self.headers, json=self._body(messages, True)
                ) as resp:
                    resp.raise_for_status()
                    async for line in resp.aiter_lines():
                        if not line.startswith("data:"):
                            continue
                        data = line[5:].strip()
                        if data == "[DONE]":
                            break
                        delta = json.loads(data)["choices"][0].get("delta", {}).get("content")
                        if delta:
                            yield delta
        except (httpx.HTTPError, KeyError, IndexError, ValueError) as exc:
            raise LLMError(f"大模型服务调用失败：{exc}") from exc


def get_provider() -> LLMProvider | None:
    s = get_settings()
    if not s.ai_enabled:
        return None
    return OpenAICompatibleProvider(s.ai_base_url, s.ai_api_key, s.ai_model, s.ai_timeout)


SUMMARY_PROMPT = "你是企业知识库助手。请用简洁的中文为下面的文档写一段摘要，并列出 3-5 个要点。"


def page_context_message(title: str, text: str) -> dict:
    limit = get_settings().ai_max_input_chars
    return {"role": "system", "content": f"以下是当前文档《{title or '无标题'}》的内容：\n\n{text[:limit]}"}
