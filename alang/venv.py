"""虚拟环境算子 —— 对应「模拟生产部署 + 二维码接入」诉求。

    with virtual_env(agent, "prod-like") as env:
        env.deploy()                 # 落部署清单 manifest.json
        env.probe(["问题1", "问题2"])  # 虚拟环境里跑一轮样本，看表现
        env.qr()                     # 生成接入二维码（需 qrcode 库；缺省给文本占位）

当前是「本地虚拟环境」：deploy 生成可审阅的部署清单，probe 在隔离目录里实测
agent 在 prod-like 画像下的表现；serve() 起本地 HTTP 沙箱（仅 127.0.0.1 回环），
配合 qr() 让「二维码接入」真正闭环。
"""
from __future__ import annotations

import json
import threading
import time
import urllib.parse
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from .agent import Agent


class _DeployHandler(BaseHTTPRequestHandler):
    """serve() 用的请求处理器；env 由 serve() 动态注入为类属性。"""
    env: "DeployEnv"  # noqa: F821

    def log_message(self, *args: Any) -> None:
        pass

    def _json(self, code: int, obj: dict[str, Any]) -> None:
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        path = urllib.parse.urlparse(self.path).path
        if path in ("/", "/health"):
            self._json(200, {"ok": True, "agent": self.env.agent.name,
                             "version": self.env.agent.version,
                             "profile": self.env.profile,
                             "deploy_id": self.env.deploy_id})
        elif path == "/manifest":
            self._json(200, self.env.manifest)
        else:
            self._json(404, {"ok": False, "error": "not found"})

    def do_POST(self) -> None:
        path = urllib.parse.urlparse(self.path).path
        if path == "/ask":
            try:
                n = int(self.headers.get("Content-Length") or 0)
                data = json.loads(self.rfile.read(n).decode("utf-8") or "{}")
                q = str(data.get("question") or data.get("q") or "")
                ans = self.env.agent(q)
                self._json(200, {"text": ans.text, "decision": ans.decision,
                                 "intent": ans.intent, "latency_ms": ans.latency_ms,
                                 "error": ans.error})
            except Exception as exc:  # noqa: BLE001
                self._json(500, {"ok": False,
                                 "error": "%s: %s" % (type(exc).__name__, exc)})
        else:
            self._json(404, {"ok": False, "error": "not found"})


class DeployEnv:
    def __init__(self, agent: Agent, profile: str = "prod-like",
                 out_dir: str | Path | None = None) -> None:
        self.agent = agent
        self.profile = profile
        self.out_dir = Path(out_dir) if out_dir else Path.cwd() / ".alang-deploy"
        self.deploy_id = uuid.uuid4().hex[:8]
        self.manifest: dict[str, Any] = {}
        self._server: ThreadingHTTPServer | None = None
        self._base_url: str | None = None
        self.qr_note = ""

    def __enter__(self) -> "DeployEnv":
        self.deploy()
        return self

    def __exit__(self, *exc: Any) -> None:
        self.stop()

    def deploy(self) -> dict[str, Any]:
        self.out_dir.mkdir(parents=True, exist_ok=True)
        try:
            health = self.agent.health()
        except Exception as exc:  # noqa: BLE001
            health = {"ok": False, "error": "%s: %s" % (type(exc).__name__, exc)}
        try:
            describe = self.agent.describe()
        except Exception as exc:  # noqa: BLE001
            describe = {"error": "%s: %s" % (type(exc).__name__, exc)}
        self.manifest = {
            "a_lang": "deploy",
            "deploy_id": self.deploy_id,
            "profile": self.profile,
            "agent": self.agent.name,
            "version": self.agent.version,
            "deployed_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "health": health,
            "describe": describe,
        }
        (self.out_dir / "manifest.json").write_text(
            json.dumps(self.manifest, ensure_ascii=False, indent=2), encoding="utf-8")
        return self.manifest

    def probe(self, questions: list[str]) -> list[dict[str, Any]]:
        """在虚拟环境里跑一轮样本，落 probe.jsonl，返回逐条记录。"""
        recs: list[dict[str, Any]] = []
        for q in questions:
            ans = self.agent(q)
            recs.append({
                "q": q, "text": ans.text, "decision": ans.decision,
                "intent": ans.intent, "latency_ms": ans.latency_ms, "error": ans.error,
            })
        (self.out_dir / "probe.jsonl").write_text(
            "\n".join(json.dumps(r, ensure_ascii=False) for r in recs), encoding="utf-8")
        return recs

    # ---- 本地 HTTP 沙箱 --
    def serve(self, host: str = "127.0.0.1", port: int = 0) -> str:
        """起本地 HTTP 沙箱（仅回环地址），返回 base_url。扫码即可命中该部署。"""
        if self._server is not None:
            return self._base_url or ""
        if not self.manifest:
            self.deploy()
        handler = type("_DeployHandler", (_DeployHandler,), {"env": self})
        srv = ThreadingHTTPServer((host, port), handler)
        self._server = srv
        self._base_url = "http://%s:%d" % (host, srv.server_address[1])
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        return self._base_url

    def stop(self) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
            self._server = None

    @property
    def base_url(self) -> str | None:
        return self._base_url

    def qr(self, path: str | Path | None = None) -> str:
        """生成接入二维码文件的路径；未安装 qrcode 时落文本占位并设置 qr_note。"""
        if self._base_url:
            payload = self._base_url
        else:
            payload = json.dumps({
                "a_lang": "deploy", "deploy_id": self.deploy_id,
                "agent": self.agent.name, "version": self.agent.version,
                "profile": self.profile,
            }, ensure_ascii=False)
        self.qr_note = ""
        try:
            import qrcode  # type: ignore
            img = qrcode.make(payload)
            p = Path(path) if path else self.out_dir / "deploy.png"
            img.save(str(p))
            return str(p)
        except ImportError:
            p = Path(path) if path else self.out_dir / "deploy.qr.txt"
            p.write_text(payload + "\n", encoding="utf-8")
            self.qr_note = "未安装 qrcode 库，仅输出扫码内容文本，非可扫描二维码"
            return str(p)

    def summary(self) -> dict[str, Any]:
        return {"deploy_id": self.deploy_id, "agent": self.agent.name,
                "profile": self.profile, "out_dir": str(self.out_dir)}


def virtual_env(agent: Agent, profile: str = "prod-like",
                out_dir: str | Path | None = None) -> DeployEnv:
    return DeployEnv(agent, profile=profile, out_dir=out_dir)
