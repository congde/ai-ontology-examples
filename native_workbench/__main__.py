"""Local HTTP entry point for the book's equipment repair system."""

import argparse
import json
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import traceback
from urllib.parse import parse_qs, urlsplit

from repair_system.domain import DomainError, authorize, load_scenario

from .evaluation import run_evaluation
from .ontology import describe_ontology
from .runtime import Workbench


ROOT = Path(__file__).parent
STATIC = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/style.css": ("style.css", "text/css; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
}
WRITE_ACTIONS = {"propose", "approve", "submit", "feedback", "dispatch", "claim",
                 "record_repair", "accept", "set_profile"}


class Handler(BaseHTTPRequestHandler):
    def setup(self):
        self.request.settimeout(15)
        super().setup()

    def _send(self, status, body, content_type):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "same-origin")
        self.send_header("Content-Security-Policy",
                         "default-src 'self'; object-src 'none'; base-uri 'none'; "
                         "frame-ancestors 'none'; form-action 'none'")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, data, status=HTTPStatus.OK):
        body = json.dumps(data, ensure_ascii=False, allow_nan=False).encode("utf-8")
        self._send(status, body, "application/json; charset=utf-8")

    def _local(self):
        host = self.headers.get("Host", "")
        origin = self.headers.get("Origin")
        if host in self.server.allowed_hosts and (origin is None or origin == f"http://{host}"):
            return True
        self._json({"error": "请从本机工作台地址访问。"}, HTTPStatus.FORBIDDEN)
        return False

    def _handle_error(self, error):
        if isinstance(error, (DomainError, ValueError)):
            self._json({"error": str(error)}, HTTPStatus.UNPROCESSABLE_ENTITY)
        else:
            traceback.print_exc()
            self._json({"error": "本次操作未完成，请查看服务日志。"},
                       HTTPStatus.INTERNAL_SERVER_ERROR)

    def do_GET(self):
        if not self._local():
            return
        try:
            path = urlsplit(self.path)
            if path.path in STATIC:
                name, mime = STATIC[path.path]
                self._send(HTTPStatus.OK, (ROOT / "web" / name).read_bytes(), mime)
            elif path.path == "/api/health":
                self._json({"status": "ok"})
            elif path.path == "/api/catalog":
                self._json(self.server.catalog)
            elif path.path == "/api/state":
                query = parse_qs(path.query, max_num_fields=4)
                actor = query.get("actor", [self.server.catalog["actors"][0]["id"]])[0]
                alarm = query.get("alarm_id", [None])[0]
                self._json(self.server.workbench.state(actor, alarm))
            else:
                self._json({"error": "没有这个入口。"}, HTTPStatus.NOT_FOUND)
        except Exception as error:
            self._handle_error(error)

    def do_POST(self):
        if not self._local():
            return
        if self.path != "/api/actions":
            self._json({"error": "没有这个操作入口。"}, HTTPStatus.NOT_FOUND)
            return
        try:
            if self.headers.get_content_type() != "application/json" or self.headers.get("Transfer-Encoding"):
                raise DomainError("操作请求需要使用 JSON。")
            size = int(self.headers.get("Content-Length", "0"))
            if not 1 <= size <= 32768:
                raise DomainError("请求大小超出范围。")
            try:
                data = json.loads(self.rfile.read(size))
            except (UnicodeDecodeError, json.JSONDecodeError):
                raise DomainError("无法解析操作请求。") from None
            if not isinstance(data, dict):
                raise DomainError("操作请求须为 JSON 对象。")
            actor, action = data.pop("actor", None), data.pop("action", None)
            if not isinstance(actor, str) or not isinstance(action, str):
                raise DomainError("请提供操作岗位和动作。")
            if self.server.catalog["read_only"] and action in WRITE_ACTIONS:
                raise DomainError("当前暂停业务写入，仍可取证和反查回执。")
            if action == "evaluate":
                authorize(self.server.workbench.scenario, actor, "audit")
                if data:
                    raise DomainError("复测不需要业务操作参数。")
                result = run_evaluation()
            else:
                result = self.server.workbench.action(actor, action, data)
            status = (HTTPStatus.ACCEPTED if isinstance(result, dict)
                      and result.get("status") == "待反查" else HTTPStatus.OK)
            self._json(result, status)
        except Exception as error:
            self._handle_error(error)

    def log_message(self, format, *args):
        pass


def create_server(scenario, db_path, *, port=0, allow_live=False, read_only=False):
    db_path = Path(db_path).resolve()
    if any(db_path.with_name(f"{db_path.stem}.{label}.sqlite3").exists()
           for label in ("accounts", "records")):
        raise DomainError("请选择工作台专用的 SQLite 文件。")
    db_path.parent.mkdir(parents=True, exist_ok=True)
    workbench = Workbench(scenario, db_path, allow_live=allow_live)
    actors = workbench.actors()
    if not actors:
        raise DomainError("场景至少需要一个岗位。")
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    server.workbench = workbench
    server.catalog = {
        "actors": actors,
        "ontology": describe_ontology(scenario),
        "chapters": json.loads((ROOT / "book-map.json").read_text(encoding="utf-8")),
        "live_enabled": allow_live,
        "read_only": read_only,
    }
    server.allowed_hosts = {f"127.0.0.1:{server.server_port}", f"localhost:{server.server_port}"}
    return server


def main():
    parser = argparse.ArgumentParser(description="启动随书设备维修业务系统")
    parser.add_argument("--port", type=int, default=8766, help="本机 HTTP 端口")
    parser.add_argument("--db", type=Path, default=Path("data/book-workbench.sqlite3"),
                        help="持久保存办理和审计记录的 SQLite 文件")
    parser.add_argument("--scenario", type=Path, help="留空使用书中告警场景，或指定同结构的案例 JSON")
    parser.add_argument("--read-only", action="store_true", help="暂停办理和反馈，保留取证、反查和评测")
    parser.add_argument("--live-model", action="store_true", help="允许可配置的模型提出只读取证建议")
    args = parser.parse_args()
    if not 0 <= args.port <= 65535:
        parser.error("端口范围为 0 到 65535。")
    try:
        server = create_server(load_scenario(args.scenario), args.db, port=args.port,
                               allow_live=args.live_model, read_only=args.read_only)
    except (OSError, ValueError) as error:
        parser.exit(1, f"{error}\n")
    print(f"随书维修业务系统 http://127.0.0.1:{server.server_port}", flush=True)
    print(f"办理数据库 {args.db.resolve()}", flush=True)
    try:
        with server:
            server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
