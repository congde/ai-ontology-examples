import json
import re
import sqlite3
from contextlib import closing, contextmanager

from .domain import DomainError, authorize, evidence_fingerprint, read_evidence, validate_proposal


APPLICATION_ID = 0x41524D54
SCHEMA_VERSION = 3
AGENT_PROFILES = ("baseline", "expanded")
ORDER_LIFECYCLE_COLUMNS = (
    "assigned_to TEXT",
    "repair_round INTEGER NOT NULL DEFAULT 0 CHECK (repair_round >= 0)",
    "repair_note TEXT",
    "repaired_by TEXT",
    "accepted_by TEXT",
    "acceptance_note TEXT",
    "acceptance_approved INTEGER CHECK (acceptance_approved IN (0, 1))",
)
SCHEMA = (
    """
CREATE TABLE IF NOT EXISTS requests (
    number INTEGER PRIMARY KEY,
    alarm_id TEXT UNIQUE NOT NULL,
    device_id TEXT NOT NULL,
    evidence TEXT NOT NULL,
    approved_fingerprint TEXT,
    approver TEXT,
    CHECK ((approved_fingerprint IS NULL) = (approver IS NULL))
)
""",
    """
CREATE TABLE IF NOT EXISTS work_orders (
    number INTEGER PRIMARY KEY,
    request_number INTEGER UNIQUE NOT NULL REFERENCES requests(number),
    status TEXT NOT NULL
)
""",
    """
CREATE TABLE IF NOT EXISTS events (
    number INTEGER PRIMARY KEY,
    request_number INTEGER NOT NULL REFERENCES requests(number),
    recorded_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    event TEXT NOT NULL,
    actor TEXT NOT NULL,
    detail TEXT NOT NULL
)
""",
)


class ReceiptUnknown(RuntimeError):
    """The simulated receiver committed the request, but the reply did not arrive."""

    def __init__(self, request_id):
        self.request_id = request_id
        super().__init__(f"{request_id} 提交响应超时，请按原申请号反查")


def _serialize(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _identifier(prefix, number):
    return f"{prefix}-{number:03d}"


def _required_note(note):
    if not isinstance(note, str) or not note.strip():
        raise DomainError("请填写办理说明")
    return note.strip()


class Workflow:
    def __init__(self, db_path, scenario):
        self.db_path = db_path
        self.scenario = scenario
        with self._transaction(write=True) as db:
            app_id = db.execute("PRAGMA application_id").fetchone()[0]
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if app_id == APPLICATION_ID and version == SCHEMA_VERSION:
                return
            if app_id == 0 and version == 0:
                existing = db.execute(
                    "SELECT 1 FROM sqlite_schema WHERE name NOT LIKE 'sqlite_%' LIMIT 1"
                ).fetchone()
                if existing is not None:
                    raise DomainError("该数据库不适用于此工作流，请选择新的 SQLite 文件")
                for statement in SCHEMA:
                    db.execute(statement)
                db.execute(f"PRAGMA application_id = {APPLICATION_ID}")
            elif app_id != APPLICATION_ID or version not in (1, 2):
                raise DomainError("该数据库不适用于此工作流，请选择新的 SQLite 文件")
            if version < 2:
                for definition in ORDER_LIFECYCLE_COLUMNS:
                    db.execute(f"ALTER TABLE work_orders ADD COLUMN {definition}")
            db.execute("""
                CREATE TABLE agent_profile_changes (
                    number INTEGER PRIMARY KEY,
                    profile TEXT NOT NULL CHECK (profile IN ('baseline', 'expanded')),
                    actor TEXT NOT NULL,
                    recorded_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
                )
            """)
            db.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")

    @staticmethod
    def _agent_profile(db):
        row = db.execute(
            "SELECT profile, actor, recorded_at FROM agent_profile_changes ORDER BY number DESC LIMIT 1"
        ).fetchone()
        return dict(row) if row is not None else {"profile": "baseline", "actor": None, "recorded_at": None}

    def agent_profile(self):
        with self._transaction() as db:
            return self._agent_profile(db)

    def set_agent_profile(self, actor, profile):
        authorize(self.scenario, actor, "audit")
        if profile not in AGENT_PROFILES:
            raise DomainError("请选择基础或扩充分类器")
        with self._transaction(write=True) as db:
            if self._agent_profile(db)["profile"] != profile:
                db.execute("INSERT INTO agent_profile_changes (profile, actor) VALUES (?, ?)", (profile, actor))
            return self._agent_profile(db)

    def _connect(self):
        db = sqlite3.connect(self.db_path, timeout=10)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys = ON")
        return db

    @contextmanager
    def _transaction(self, write=False):
        with closing(self._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield db

    def _request(self, db, actor, operation, request_id):
        match = re.fullmatch(r"R-([0-9]{3,18})", request_id)
        if not match or _identifier("R", int(match[1])) != request_id:
            raise DomainError("无效的申请号")
        request = db.execute(
            "SELECT * FROM requests WHERE number = ?", (int(match[1]),)
        ).fetchone()
        if request is None:
            raise DomainError("未找到可访问的申请")
        try:
            authorize(self.scenario, actor, operation, request["device_id"])
        except DomainError:
            raise DomainError("未找到可访问的申请") from None
        return request

    @staticmethod
    def _receipt(db, request):
        order = db.execute(
            "SELECT number, status FROM work_orders WHERE request_number = ?",
            (request["number"],),
        ).fetchone()
        if order is None:
            return None
        return {
            "request_id": _identifier("R", request["number"]),
            "work_order_id": _identifier("W", order["number"]),
            "status": order["status"],
            "result": "已创建",
        }

    @staticmethod
    def _event(db, request_number, event, actor, **detail):
        db.execute(
            "INSERT INTO events (request_number, event, actor, detail) VALUES (?, ?, ?, ?)",
            (request_number, event, actor, _serialize(detail)),
        )

    def _verify_evidence(self, request, actor):
        evidence = read_evidence(self.scenario, request["alarm_id"], actor)
        if _serialize(evidence) != request["evidence"]:
            raise DomainError("证据已变化，请重新提出草案并审批")
        return evidence_fingerprint(evidence)

    def propose(self, actor, alarm_id, proposal):
        authorize(self.scenario, actor, "propose")
        validate_proposal(proposal, alarm_id)
        evidence = read_evidence(self.scenario, alarm_id, actor)
        device_id = evidence["device_id"]
        authorize(self.scenario, actor, "propose", device_id)
        snapshot = _serialize(evidence)
        status = "待审批"
        with self._transaction(write=True) as db:
            request = db.execute("SELECT * FROM requests WHERE alarm_id = ?", (alarm_id,)).fetchone()
            if request is None:
                if evidence["repair_result"] is not None:
                    raise DomainError("本次告警已有维修结论，请由业务岗位核实后续安排")
                cursor = db.execute(
                    "INSERT INTO requests (alarm_id, device_id, evidence) VALUES (?, ?, ?)",
                    (alarm_id, device_id, snapshot),
                )
                number = cursor.lastrowid
                self._event(db, number, "draft_created", actor, evidence=evidence)
            else:
                number = request["number"]
                authorize(self.scenario, actor, "propose", request["device_id"])
                if request["device_id"] != device_id:
                    raise DomainError("告警关联的设备已变化，请由业务岗位核实")
                if self._receipt(db, request) is not None:
                    status = "已创建"
                    evidence = json.loads(request["evidence"])
                elif evidence["repair_result"] is not None:
                    raise DomainError("本次告警已有维修结论，请由业务岗位核实后续安排")
                elif request["evidence"] != snapshot:
                    db.execute(
                        """UPDATE requests SET evidence = ?,
                           approved_fingerprint = NULL, approver = NULL WHERE number = ?""",
                        (snapshot, number),
                    )
                    self._event(db, number, "evidence_updated", actor, evidence=evidence)
                elif request["approver"] is not None:
                    status = "已批准"
        return {"request_id": _identifier("R", number), "status": status, "evidence": evidence}

    def approve(self, actor, request_id):
        authorize(self.scenario, actor, "approve")
        status = "已批准"
        with self._transaction(write=True) as db:
            request = self._request(db, actor, "approve", request_id)
            if self._receipt(db, request) is not None:
                status = "已创建"
            else:
                fingerprint = self._verify_evidence(request, actor)
                if request["approver"] != actor or request["approved_fingerprint"] != fingerprint:
                    db.execute(
                        "UPDATE requests SET approved_fingerprint = ?, approver = ? WHERE number = ?",
                        (fingerprint, actor, request["number"]),
                    )
                    self._event(db, request["number"], "approved", actor,
                                evidence_fingerprint=fingerprint)
        return {"request_id": request_id, "status": status}

    def submit(self, actor, request_id, *, simulate_timeout=False):
        authorize(self.scenario, actor, "submit")
        with self._transaction(write=True) as db:
            request = self._request(db, actor, "submit", request_id)
            receipt = self._receipt(db, request)
            if receipt is None:
                if request["approver"] is None:
                    raise DomainError("申请尚未审批")
                authorize(self.scenario, request["approver"], "approve", request["device_id"])
                fingerprint = self._verify_evidence(request, actor)
                if fingerprint != request["approved_fingerprint"]:
                    raise DomainError("批准的证据版本与本次提交不一致")
                db.execute(
                    "INSERT INTO work_orders (request_number, status) VALUES (?, ?)",
                    (request["number"], "待派工"),
                )
                receipt = self._receipt(db, request)
                self._event(db, request["number"], "order_created", actor, **receipt)
            if simulate_timeout:
                self._event(db, request["number"], "response_lost", actor)
        if simulate_timeout:
            raise ReceiptUnknown(request_id)
        return receipt

    def receipt(self, actor, request_id):
        authorize(self.scenario, actor, "receipt")
        with self._transaction() as db:
            request = self._request(db, actor, "receipt", request_id)
            return self._receipt(db, request) or {
                "request_id": request_id,
                "status": "尚无工单回执",
            }

    @staticmethod
    def _response_pending(db, request_number):
        last = db.execute(
            """SELECT event FROM events
               WHERE request_number = ? AND event IN ('response_lost', 'receipt_reconciled')
               ORDER BY number DESC LIMIT 1""",
            (request_number,),
        ).fetchone()
        return last is not None and last["event"] == "response_lost"

    def reconcile_receipt(self, actor, request_id):
        """Read the receipt and record the first successful check after a lost response."""
        authorize(self.scenario, actor, "receipt")
        with self._transaction(write=True) as db:
            request = self._request(db, actor, "receipt", request_id)
            receipt = self._receipt(db, request)
            if receipt is None:
                return {"request_id": request_id, "status": "尚无工单回执"}
            if self._response_pending(db, request["number"]):
                self._event(db, request["number"], "receipt_reconciled", actor, **receipt)
            return receipt

    @staticmethod
    def _load_order(db, request_number):
        return db.execute(
            "SELECT * FROM work_orders WHERE request_number = ?", (request_number,),
        ).fetchone()

    @staticmethod
    def _order_view(request_id, order):
        accepted = order["acceptance_approved"]
        return {
            "request_id": request_id,
            "work_order_id": _identifier("W", order["number"]),
            "status": order["status"],
            "result": "已创建",
            "assigned_to": order["assigned_to"],
            "repair_round": order["repair_round"],
            "repair_note": order["repair_note"],
            "repaired_by": order["repaired_by"],
            "accepted_by": order["accepted_by"],
            "acceptance_note": order["acceptance_note"],
            "acceptance_approved": bool(accepted) if accepted is not None else None,
        }

    def get_order(self, request_id, actor):
        authorize(self.scenario, actor, "receipt")
        with self._transaction() as db:
            request = self._request(db, actor, "receipt", request_id)
            order = self._load_order(db, request["number"])
            if order is None:
                return None
            if self._response_pending(db, request["number"]):
                return {"request_id": request_id, "status": "待反查"}
            return self._order_view(request_id, order)

    def _order_for_action(self, db, actor, operation, request_id):
        request = self._request(db, actor, operation, request_id)
        order = self._load_order(db, request["number"])
        if order is None:
            raise DomainError("请先创建维修工单")
        if self._response_pending(db, request["number"]):
            raise DomainError("提交回执待反查，请先确认工单已创建")
        return request, order

    def dispatch(self, actor, request_id, assigned_to, *, expected_assigned_to=None):
        authorize(self.scenario, actor, "dispatch")
        if not isinstance(assigned_to, str) or not assigned_to.strip():
            raise DomainError("请选择受派技师")
        if expected_assigned_to is not None and (
            not isinstance(expected_assigned_to, str) or not expected_assigned_to.strip()
        ):
            raise DomainError("请填写工单原受派技师的账号")
        with self._transaction(write=True) as db:
            request, order = self._order_for_action(db, actor, "dispatch", request_id)
            authorize(self.scenario, assigned_to, "perform", request["device_id"])
            if order["assigned_to"] == assigned_to:
                return self._order_view(request_id, order)
            detail = {"work_order_id": _identifier("W", order["number"]), "assigned_to": assigned_to}
            if order["status"] == "待派工" and expected_assigned_to is None:
                event = "order_dispatched"
            elif order["status"] == "维修中":
                if expected_assigned_to is None or expected_assigned_to != order["assigned_to"]:
                    raise DomainError("请刷新工单并确认需要更换的受派技师")
                event = "order_reassigned"
                detail.update(previous_assigned_to=order["assigned_to"], repair_round=order["repair_round"])
            else:
                raise DomainError("该工单已经派出或完成，请核对当前工单状态")
            db.execute(
                "UPDATE work_orders SET status = '待接单', assigned_to = ? WHERE number = ?",
                (assigned_to, order["number"]),
            )
            self._event(db, request["number"], event, actor, **detail)
            return self._order_view(request_id, self._load_order(db, request["number"]))

    @staticmethod
    def _require_assignee(order, actor):
        if order["assigned_to"] != actor:
            raise DomainError("只有受派技师可以办理这张工单")

    def claim(self, actor, request_id):
        authorize(self.scenario, actor, "perform")
        with self._transaction(write=True) as db:
            request, order = self._order_for_action(db, actor, "perform", request_id)
            self._require_assignee(order, actor)
            if order["status"] != "待接单":
                return self._order_view(request_id, order)
            db.execute("UPDATE work_orders SET status = '维修中' WHERE number = ?", (order["number"],))
            self._event(db, request["number"], "work_claimed", actor,
                        work_order_id=_identifier("W", order["number"]))
            return self._order_view(request_id, self._load_order(db, request["number"]))

    def record_repair(self, actor, request_id, note, *, expected_round):
        authorize(self.scenario, actor, "perform")
        note = _required_note(note)
        if type(expected_round) is not int or expected_round < 0:
            raise DomainError("维修轮次须为非负整数")
        with self._transaction(write=True) as db:
            request, order = self._order_for_action(db, actor, "perform", request_id)
            self._require_assignee(order, actor)
            current_round = order["repair_round"]
            if expected_round != current_round:
                if (expected_round + 1 == current_round and order["repaired_by"] == actor
                        and order["repair_note"] == note):
                    return self._order_view(request_id, order)
                raise DomainError("维修轮次已变化，请刷新工单")
            if order["status"] != "维修中":
                raise DomainError("请在维修中提交本轮维修记录")
            new_round = current_round + 1
            db.execute(
                """UPDATE work_orders SET status = '待验收', repair_round = ?, repair_note = ?,
                   repaired_by = ?, accepted_by = NULL, acceptance_note = NULL,
                   acceptance_approved = NULL WHERE number = ?""",
                (new_round, note, actor, order["number"]),
            )
            self._event(db, request["number"], "repair_recorded", actor,
                        work_order_id=_identifier("W", order["number"]), repair_round=new_round, note=note)
            return self._order_view(request_id, self._load_order(db, request["number"]))

    def accept(self, actor, request_id, approved, note, *, repair_round):
        authorize(self.scenario, actor, "accept")
        note = _required_note(note)
        if not isinstance(approved, bool):
            raise DomainError("验收结果须为布尔值")
        if type(repair_round) is not int or repair_round < 1:
            raise DomainError("验收须指定已提交的维修轮次")
        with self._transaction(write=True) as db:
            request, order = self._order_for_action(db, actor, "accept", request_id)
            if order["repaired_by"] == actor:
                raise DomainError("维修人不能验收自己的维修记录")
            if order["repair_round"] != repair_round:
                raise DomainError("维修轮次已变化，请刷新工单")
            if order["status"] != "待验收":
                if (order["accepted_by"] == actor and order["acceptance_approved"] == approved
                        and order["acceptance_note"] == note):
                    return self._order_view(request_id, order)
                raise DomainError("工单当前不在待验收状态")
            status = "关闭" if approved else "维修中"
            db.execute(
                """UPDATE work_orders SET status = ?, accepted_by = ?, acceptance_note = ?,
                   acceptance_approved = ? WHERE number = ?""",
                (status, actor, note, approved, order["number"]),
            )
            event = "acceptance_approved" if approved else "acceptance_rejected"
            self._event(db, request["number"], event, actor,
                        work_order_id=_identifier("W", order["number"]), repair_round=repair_round, note=note)
            return self._order_view(request_id, self._load_order(db, request["number"]))

    def list_requests(self, actor):
        authorize(self.scenario, actor, "receipt")
        with self._transaction() as db:
            rows = db.execute(
                """SELECT r.number, r.alarm_id, r.device_id, r.approver, w.status AS order_status
                   FROM requests r LEFT JOIN work_orders w ON w.request_number = r.number
                   ORDER BY r.number""",
            )
            requests = []
            for row in rows:
                try:
                    authorize(self.scenario, actor, "receipt", row["device_id"])
                except DomainError:
                    continue
                if row["order_status"] is not None:
                    status = "待反查" if self._response_pending(db, row["number"]) else row["order_status"]
                else:
                    status = "待审批" if row["approver"] is None else "已批准"
                requests.append({
                    "request_id": _identifier("R", row["number"]),
                    "alarm_id": row["alarm_id"],
                    "device_id": row["device_id"],
                    "status": status,
                })
            return requests

    def record_feedback(self, actor, request_id, note):
        authorize(self.scenario, actor, "audit")
        if not isinstance(note, str) or not note.strip():
            raise DomainError("复盘意见须填写文字")
        note = note.strip()
        with self._transaction(write=True) as db:
            request = self._request(db, actor, "audit", request_id)
            self._event(db, request["number"], "feedback_recorded", actor, note=note)
        return {"request_id": request_id, "status": "已记录", "note": note}

    def history(self, actor, request_id):
        authorize(self.scenario, actor, "audit")
        with self._transaction() as db:
            request = self._request(db, actor, "audit", request_id)
            rows = db.execute(
                """SELECT event, actor, recorded_at, detail FROM events
                   WHERE request_number = ? ORDER BY number""",
                (request["number"],),
            ).fetchall()
        return [dict(row, detail=json.loads(row["detail"])) for row in rows]

    def metrics(self, actor):
        authorize(self.scenario, actor, "audit")
        counts = {"requests": 0, "approved": 0, "created": 0}
        with self._transaction() as db:
            rows = db.execute(
                """SELECT r.device_id, r.approver, w.number AS order_number
                   FROM requests r LEFT JOIN work_orders w ON w.request_number = r.number"""
            )
            for row in rows:
                try:
                    authorize(self.scenario, actor, "audit", row["device_id"])
                except DomainError:
                    continue
                counts["requests"] += 1
                counts["approved"] += row["approver"] is not None
                counts["created"] += row["order_number"] is not None
        counts["creation_rate"] = counts["created"] / counts["requests"] if counts["requests"] else None
        return counts
