"""Prometheus 监控指标。

- API：请求数、耗时（按路由模板汇总，不按具体 id，避免指标爆炸），以及抓取时从数据库读取的业务指标。
  API 是多进程（uvicorn --workers），启动脚本会设置 PROMETHEUS_MULTIPROC_DIR，各进程的指标在抓取时合并。
- 协同服务：房间数、连接数、待发送消息数（单进程，直接在 /metrics 输出）。
- 后台任务：任务执行次数与耗时，worker 进程在 WORKER_METRICS_PORT 上暴露。
"""

import os
import time

from prometheus_client import CONTENT_TYPE_LATEST, REGISTRY, CollectorRegistry, Counter, Histogram, generate_latest

REQUESTS = Counter("weimian_http_requests_total", "HTTP 请求数", ["method", "route", "status"])
LATENCY = Histogram(
    "weimian_http_request_duration_seconds", "HTTP 请求耗时", ["method", "route"],
    buckets=(0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10, 30),
)
JOBS = Counter("weimian_jobs_total", "后台任务执行次数", ["type", "result"])
JOB_SECONDS = Histogram("weimian_job_duration_seconds", "后台任务耗时", ["type"],
                        buckets=(0.1, 0.5, 1, 5, 15, 60, 300, 900))

CONTENT_TYPE = CONTENT_TYPE_LATEST


def registry() -> CollectorRegistry:
    if os.environ.get("PROMETHEUS_MULTIPROC_DIR"):
        from prometheus_client import multiprocess

        reg = CollectorRegistry()
        multiprocess.MultiProcessCollector(reg)
        return reg
    return REGISTRY


def render(extra: list[str] | None = None) -> bytes:
    out = generate_latest(registry())
    if extra:
        out += ("\n".join(extra) + "\n").encode()
    return out


def gauge_lines(name: str, help_text: str, samples: list[tuple[dict[str, str], float]]) -> list[str]:
    lines = [f"# HELP {name} {help_text}", f"# TYPE {name} gauge"]
    for labels, value in samples:
        label = ",".join(f'{k}="{v}"' for k, v in labels.items())
        lines.append(f"{name}{{{label}}} {value}" if label else f"{name} {value}")
    return lines


class MetricsMiddleware:
    """纯 ASGI 中间件：不影响流式响应和 WebSocket。"""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope.get("path") == "/metrics":
            await self.app(scope, receive, send)
            return
        start = time.perf_counter()
        status = {"code": 500}

        async def _send(message):
            if message["type"] == "http.response.start":
                status["code"] = message["status"]
            await send(message)

        try:
            await self.app(scope, receive, _send)
        finally:
            route = scope.get("route")
            path = getattr(route, "path", None) or "unmatched"
            method = scope.get("method", "GET")
            REQUESTS.labels(method, path, str(status["code"])).inc()
            LATENCY.labels(method, path).observe(time.perf_counter() - start)
