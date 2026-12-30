"""Serve the read-only message workspace on 127.0.0.1, using only Python stdlib."""
from __future__ import annotations

import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import secrets
import threading
import time
from daily import Daily
from urllib.parse import parse_qs, urlsplit

from message_query import MessageQuery, QueryChanged, QueryError, StorageUnavailable
from collection import CollectionError, CollectionService
from digest import DigestService
from model_client import DigestError

ROOT = Path(__file__).resolve().parent


class QueryServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address, reader: MessageQuery, collection=None, digest=None):
        if address[0] != "127.0.0.1":
            raise ValueError("query server must bind to 127.0.0.1")
        self.reader = reader
        self.collection = collection or CollectionService(reader.path.parent)
        self.digest = digest or DigestService(reader, reader.path.parent)
        self.daily = Daily(reader, self.collection)
        self.token = secrets.token_hex(32)
        self.web = ROOT / "web"
        super().__init__(address, QueryHandler)
        self.authority = f"127.0.0.1:{self.server_address[1]}"
        self.origin = "http://" + self.authority


class QueryHandler(BaseHTTPRequestHandler):
    server: QueryServer

    def log_message(self, *_):
        # Request URLs can contain private account/conversation identifiers.
        pass

    def _respond(self, status: int, body: bytes, content_type: str):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", "default-src 'self'; script-src 'self'; "
                         "style-src 'self'; img-src 'self'; connect-src 'self'; "
                         "frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, status: int, value: dict):
        self._respond(status, json.dumps(value, ensure_ascii=False).encode(), "application/json; charset=utf-8")

    def _allowed_host(self) -> bool:
        return self.headers.get("Host") == self.server.authority

    def _discard_small_body(self):
        # Closing a socket with an unread POST body can reset the response on Windows.
        # Drain only bounded bodies and never wait indefinitely for a rejected client.
        if getattr(self, "_body_consumed", False):
            return
        previous_timeout = self.connection.gettimeout()
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if 0 < size <= 65536:
                self.connection.settimeout(1)
                self.rfile.read(size)
        except (ValueError, OSError):
            pass
        finally:
            self._body_consumed = True
            self.connection.settimeout(previous_timeout)

    def do_GET(self):
        if not self._allowed_host() or self.headers.get("Origin") not in (None, self.server.origin):
            self._json(403, {"error": "仅允许本机工作台访问。"})
            return
        if len(self.path) > 8192:
            self._json(414, {"error": "请求过长。"})
            return
        try:
            url = urlsplit(self.path)
            if url.path in ("/", "/app.js", "/collection.js", "/digest.js", "/styles.css", "/favicon.svg"):
                if url.path == "/":
                    content = (self.server.web / "index.html").read_text(encoding="utf-8")
                    if getattr(self.server, "demo", False):
                        content = content.replace("本地消息工作台", "演示模式 · 仅模拟消息 · 退出后清空")
                    if getattr(self.server, "local_store", False):
                        content = content.replace("<body>", '<body data-local-store="true">')
                        content = content.replace("本地消息工作台", "本地消息库 · 只读 · 不连接微信")
                    if hasattr(self.server, "preview_status"):
                        content = content.replace("本地消息库 · 只读 · 不连接微信", "通知预览 · 按标题归组 · 可能遗漏")
                        content = content.replace('data-local-store="true"', 'data-local-store="true" data-previews="true"')
                    if getattr(self.server, "row_mode", False):
                        content = content.replace("通知预览 · 按标题归组 · 可能遗漏", "会话选区 · 本地 OCR · 可能遗漏")
                    body = content.replace("__SESSION_TOKEN__", self.server.token).encode()
                    content_type = "text/html; charset=utf-8"
                else:
                    body = (self.server.web / url.path[1:]).read_bytes()
                    content_type = {"/app.js": "text/javascript; charset=utf-8",
                                    "/collection.js": "text/javascript; charset=utf-8",
                                    "/digest.js": "text/javascript; charset=utf-8",
                                    "/styles.css": "text/css; charset=utf-8",
                                    "/favicon.svg": "image/svg+xml"}[url.path]
                self._respond(200, body, content_type)
                return
            if not secrets.compare_digest(self.headers.get("X-Digest-Token", "").encode(), self.server.token.encode()):
                self._json(403, {"error": "本地会话已失效，请刷新页面。"})
                return
            if url.path == "/api/preview-status" and hasattr(self.server, "preview_status"):
                status = dict(self.server.preview_status)
                checked = status.pop("checked", None)
                if checked is not None and time.monotonic() - checked > 20:
                    status["error"] = "超过 20 秒未收到识别结果，请检查微信窗口和识别进程。"
                self._json(200, status)
            elif url.path == "/api/catalog":
                self._json(200, self.server.collection.settings.decorate(self.server.reader.catalog()))
            elif url.path == "/api/daily":
                self._json(200, self.server.daily.status())
            elif url.path.startswith("/api/daily/"):
                self._json(200, self.server.daily.report(url.path[len("/api/daily/"):]))
            elif url.path == "/api/source/status":
                self._json(200, self.server.collection.settings.status())
            elif url.path == "/api/model/settings":
                self._json(200, self.server.digest.settings.public())
            elif url.path == "/api/digest/job":
                try:
                    params = parse_qs(url.query, keep_blank_values=True, max_num_fields=2)
                except ValueError as error:
                    raise DigestError("任务参数无效。") from error
                if set(params) != {"job_id"} or len(params["job_id"]) != 1:
                    raise DigestError("任务参数无效。")
                self._json(200, self.server.digest.job(params["job_id"][0]))
            elif url.path == "/api/messages":
                try:
                    query = parse_qs(url.query, keep_blank_values=True, max_num_fields=10)
                    if any(len(v) != 1 for v in query.values()) or set(query) - {
                            "account", "mode", "conversation", "start", "end", "limit", "cursor"}:
                        raise ValueError
                    values = {k: v[0] for k, v in query.items()}
                    limit = int(values.pop("limit", "50"))
                    for key in ("account", "mode", "start", "end"):
                        if key not in values:
                            raise ValueError
                except ValueError as error:
                    raise QueryError("查询参数不完整或重复，请重新选择范围。") from error
                result = self.server.reader.query(**values, limit=limit)
                self._json(200, self.server.collection.settings.decorate(result, values["account"]))
            else:
                self._json(404, {"error": "没有这个页面。"})
        except QueryChanged as error:
            self._json(409, {"error": str(error)})
        except (QueryError, CollectionError, DigestError) as error:
            self._json(400, {"error": str(error)})
        except StorageUnavailable as error:
            self._json(503, {"error": str(error)})
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as error:
            try:
                log = self.server.collection.settings.private / "query-errors.log"
                log.parent.mkdir(parents=True, exist_ok=True)
                with log.open("a", encoding="utf-8") as stream:
                    stream.write(type(error).__name__ + "\n")
            except OSError:
                pass
            self._json(500, {"error": "查询暂时失败，诊断已留在本机私有目录。"})

    def do_POST(self):
        paths = {"/api/daily": "daily", "/api/source/scan": "scan", "/api/source/plan": "save", "/api/source/collect": "collect"}
        paths.update({"/api/brief": "brief", "/api/model/settings": "model", "/api/digest/preview": "preview", "/api/digest/generate": "generate"})
        if self.path not in paths:
            self._discard_small_body()
            self._json(405, {"error": "此接口不提供写入操作。"})
            return
        if (not self._allowed_host() or self.headers.get("Origin") not in (None, self.server.origin)
                or not secrets.compare_digest(self.headers.get("X-Digest-Token", "").encode(), self.server.token.encode())):
            self._discard_small_body()
            self._json(403, {"error": "本地会话已失效，请刷新页面。"})
            return
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 <= size <= 65536 or self.headers.get_content_type() != "application/json":
                raise ValueError
            raw = self.rfile.read(size)
            self._body_consumed = True
            values = json.loads(raw) if size else {}
            if not isinstance(values, dict):
                raise ValueError
            expected = {"daily": {"enabled", "at"}, "save": {"account", "catalog_id", "mode", "conversations"},
                        "model": {"mode", "base_url", "model", "api_key", "clear_key"},
                        "brief": {"selection"}, "preview": {"selection"}, "generate": {"plan_id", "allow_remote"}}
            if paths[self.path] == "daily" and "consent" in values:
                expected["daily"].add("consent")
            if set(values) != expected.get(paths[self.path], set()):
                raise ValueError
        except (ValueError, UnicodeError):
            self._discard_small_body()
            self._json(400, {"error": "请求参数无效，请重新操作。"})
            return
        try:
            operation = paths[self.path]
            if operation == "daily":
                self._json(200, self.server.daily.configure(**values))
            elif operation == "model":
                self._json(200, self.server.digest.settings.save(**values))
            elif operation == "brief":
                self._json(200, self.server.digest.brief(values["selection"]))
            elif operation == "preview":
                self._json(200, self.server.digest.prepare(values["selection"]))
            elif operation == "generate":
                self._json(202, self.server.digest.start(**values))
            else:
                self._json(200, self.server.collection.perform(operation, values))
        except QueryChanged as error:
            self._json(409, {"error": str(error)})
        except (CollectionError, DigestError, QueryError) as error:
            self._json(400, {"error": str(error)})
        except StorageUnavailable as error:
            self._json(503, {"error": str(error)})
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as error:
            # Avoid serializing upstream paths, account names or error bodies.
            self._json(503, {"error": "操作失败，请检查微信登录状态或模型配置后重试。", "error_code": type(error).__name__})

    def unsupported(self):
        self._discard_small_body()
        self._json(405, {"error": "此接口不提供写入操作。"})

    do_PUT = do_DELETE = do_PATCH = do_OPTIONS = unsupported


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--open", action="store_true", help="open the workspace in the default browser")
    args = parser.parse_args(argv)
    if not 0 <= args.port <= 65535:
        parser.error("port must be 0..65535")
    try:
        with QueryServer(("127.0.0.1", args.port), MessageQuery(ROOT / ".private/messages.sqlite3")) as server:
            print(f"WeChat Digest: {server.origin}  (Ctrl+C to stop)", flush=True)
            worker = threading.Thread(target=server.daily.run, daemon=True)
            worker.start()
            if args.open:
                import webbrowser
                webbrowser.open(server.origin)
            try:
                server.serve_forever()
            finally:
                server.daily.stop.set()
                worker.join(timeout=10)
    except KeyboardInterrupt:
        return 0
    except OSError as error:
        print(f"Could not start the local workspace: {type(error).__name__}")
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
