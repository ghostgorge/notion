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


# 测试时替换为 httpx.MockTransport
transport: httpx.AsyncBaseTransport | None = None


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
            async with httpx.AsyncClient(timeout=self.timeout, transport=transport) as client:
                resp = await client.post(
                    f"{self.base_url}/chat/completions", headers=self.headers, json=self._body(messages, False)
                )
                resp.raise_for_status()
                return resp.json()["choices"][0]["message"]["content"]
        except (httpx.HTTPError, KeyError, IndexError, ValueError) as exc:
            raise LLMError(f"大模型服务调用失败：{exc}") from exc

    async def stream_chat(self, messages: list[dict]) -> AsyncIterator[str]:
        try:
            async with httpx.AsyncClient(timeout=self.timeout, transport=transport) as client:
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


# ---------------------------------------------------------------- 第四阶段：写作助手与知识问答

WRITE_PROMPTS = {
    "continue": "请接着下面的内容继续写一到两段，保持原有的风格、语气和格式。只输出续写的部分，不要重复原文。",
    "polish": "请润色下面的文字，使表达更通顺、专业、简洁，保持原意和原有格式。只输出润色后的文字。",
    "fix": "请纠正下面文字中的错别字、标点和语法错误，其余内容保持不变。只输出修改后的文字。",
    "shorten": "请把下面的文字精简到原来的一半左右，保留关键信息。只输出结果。",
    "expand": "请把下面的文字扩写得更充实具体，可以补充细节、示例或理由，保持原意。只输出结果。",
    "summarize": "请为下面的内容写一段简洁的摘要，并列出 3-5 个要点。",
    "translate": "请把下面的文字翻译成{language}，保持原有格式。只输出译文。",
    "outline": "请根据下面的主题写一份结构清晰的大纲，使用 Markdown 标题与列表。",
    "custom": "{instruction}",
}

WRITE_SYSTEM = (
    "你是企业知识库「{app}」中的写作助手。输出将直接插入文档，可以使用 Markdown（标题、列表、加粗、表格），"
    "不要输出“好的”“以下是”之类的开场白，也不要用代码块包裹全文。"
)

ASK_SYSTEM = (
    "你是企业知识库「{app}」的问答助手。请只根据下面提供的资料回答用户的问题：\n"
    "1. 每个关键结论后用 [编号] 标注来源，例如 [1]、[2][3]；\n"
    "2. 资料中没有的信息不要编造，资料不足时直接说明“知识库中没有找到相关内容”并给出可能的查找方向；\n"
    "3. 使用简洁的中文和 Markdown 格式（列表、加粗）作答。\n\n"
    "资料：\n{context}"
)


def write_messages(action: str, text: str, *, context: str = "", instruction: str = "", language: str = "英文", app: str = "位面") -> list[dict]:
    limit = get_settings().ai_max_input_chars
    task = WRITE_PROMPTS[action].format(language=language or "英文", instruction=instruction.strip() or "请改进下面的文字。")
    messages = [{"role": "system", "content": WRITE_SYSTEM.format(app=app)}]
    if context:
        messages.append({"role": "system", "content": f"文档上下文（供参考，不要复述）：\n{context[: limit // 2]}"})
    messages.append({"role": "user", "content": f"{task}\n\n---\n{text[:limit]}"})
    return messages
