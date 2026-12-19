"""端到端测试用的模拟大模型服务（OpenAI 兼容）。

  POST /v1/embeddings          按字符二元组哈希生成确定性向量（含少量同义词，用来验证语义召回）
  POST /v1/chat/completions    知识问答：引用第一段资料作答；写作：给原文加上可识别的标记
只依赖标准库，可直接用 weimian/server 镜像运行：
  docker compose -f docker-compose.yml -f e2e/mock-llm.compose.yml up -d
"""
import hashlib
import json
import math
import os
import re
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

DIM = int(os.environ.get("MOCK_DIM", "1024"))
SYNONYMS = {"差旅": "出差", "报销": "费用", "开销": "费用", "休假": "年假", "请假": "年假"}


def vector(text: str) -> list[float]:
    for a, b in SYNONYMS.items():
        text = text.replace(a, b)
    v = [0.0] * DIM
    grams = re.findall(r"[a-z0-9]+", text.lower())
    han = "".join(re.findall(r"[\u4e00-\u9fff]", text))
    grams += [han[i : i + 2] for i in range(len(han) - 1)]
    for g in grams:
        v[int(hashlib.md5(g.encode()).hexdigest(), 16) % DIM] += 1.0
    n = math.sqrt(sum(x * x for x in v)) or 1.0
    return [x / n for x in v]


def answer(messages: list[dict]) -> str:
    system = "\n".join(m["content"] for m in messages if m["role"] == "system")
    user = [m["content"] for m in messages if m["role"] == "user"][-1]
    if "资料：" in system:
        blocks = re.findall(r"\[(\d+)\] (《[^》]*》)[^\n]*\n(.*?)(?=\n\n\[\d+\] |\Z)", system.split("资料：", 1)[1], re.S)
        if not blocks:
            return "知识库中没有找到相关内容。"
        n, title, text = blocks[0]
        body = re.sub(r"\s+", " ", text).strip()
        lines = [f"根据{title}，{body[:80]} [{n}]"]
        if len(blocks) > 1:
            lines.append(f"\n\n另可参考{blocks[1][1]} [{blocks[1][0]}]。")
        return "".join(lines)
    task, _, text = user.partition("\n\n---\n")
    text = text.strip()
    if "继续写" in task:
        return text[-20:] + "……后续将在下周例会上确认。"
    if "大纲" in task:
        return f"## {text[:20]}\n\n- 背景\n- 目标\n- 计划"
    if "英文" in task:
        return f"[EN] {text}"
    return f"【AI】{text}"


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):  # noqa: D401 - 安静
        pass

    def _json(self, code: int, obj: dict) -> None:
        data = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        self._json(200, {"ok": True})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        if self.path.endswith("/embeddings"):
            inputs = body["input"] if isinstance(body["input"], list) else [body["input"]]
            self._json(200, {"data": [{"index": i, "embedding": vector(t)} for i, t in enumerate(inputs)]})
            return
        if self.path.endswith("/chat/completions"):
            text = answer(body["messages"])
            if not body.get("stream"):
                self._json(200, {"choices": [{"message": {"role": "assistant", "content": text}}]})
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            for i in range(0, len(text), 6):
                chunk = {"choices": [{"delta": {"content": text[i : i + 6]}}]}
                self.wfile.write(f"data: {json.dumps(chunk, ensure_ascii=False)}\n\n".encode())
                self.wfile.flush()
                time.sleep(0.03)
            self.wfile.write(b"data: [DONE]\n\n")
            return
        self._json(404, {"error": "not found"})


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", 9100), Handler).serve_forever()
