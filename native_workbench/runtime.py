"""Coordinate the book's agent and work-order services in one local workbench."""

from http.client import HTTPException
import re

from examples.ch02.check_read_proposal import admits_read
from examples.ch13.intent_training.train import ALARM, predict
from repair_system.domain import (
    DomainError,
    RECORD_FIELDS,
    ROLE_OPERATIONS,
    authorize,
    load_scenario,
)
from repair_system.model import model_proposal
from repair_system.workflow import ReceiptUnknown, Workflow

from .book_delivery import book_delivery, require_close_evidence
from .book_evidence import compare_evidence, evidence_view, handover_status, metrics_view
from .evaluation import run_evaluation, train_profiles


ACTION_FIELDS = {
    "read": ({"alarm_id"}, set()),
    "compare": (set(), {"alarm_id"}),
    "agent": ({"alarm_id"}, {"mode", "text"}),
    "propose": ({"alarm_id", "proposal"}, set()),
    "approve": ({"request_id"}, set()),
    "submit": ({"request_id"}, {"simulate_timeout"}),
    "receipt": ({"request_id"}, set()),
    "history": ({"request_id"}, set()),
    "metrics": (set(), set()),
    "feedback": ({"request_id", "note"}, set()),
    "dispatch": ({"request_id", "assigned_to"}, {"expected_assigned_to"}),
    "claim": ({"request_id"}, set()),
    "record_repair": ({"request_id", "note", "expected_round"}, set()),
    "accept": ({"request_id", "approved", "note", "repair_round"}, set()),
    "set_profile": ({"profile"}, set()),
}
EVIDENCE_RECORDS = (
    ("alarm", "alarms"),
    ("observation", "observations"),
    ("repair_result", "repair_results"),
)


def _fields(record, group):
    return {key: record[key] for key in RECORD_FIELDS[group]}


def _evidence_view(evidence):
    view = {"device_id": evidence["device_id"], "rule_version": evidence["rule_version"]}
    for key, group in EVIDENCE_RECORDS:
        record = evidence[key]
        view[key] = _fields(record, group) if record is not None else None
    return view


def _check_fields(action, payload):
    if not isinstance(action, str) or action not in ACTION_FIELDS:
        raise DomainError("不认识这项工作台操作")
    required, optional = ACTION_FIELDS[action]
    if not isinstance(payload, dict) or not required <= payload.keys() <= (required | optional):
        raise DomainError(f"{action} 的操作参数不符合约定")
    for name in ("alarm_id", "request_id"):
        if name in payload and (not isinstance(payload[name], str) or not payload[name].strip()):
            raise DomainError(f"{name} 须填写编号")


class Workbench:
    def __init__(self, scenario, db_path, *, allow_live=False):
        self.scenario = scenario if isinstance(scenario, dict) else load_scenario(scenario)
        self.workflow = Workflow(db_path, self.scenario)
        self.allow_live = allow_live
        self.profile_data = train_profiles()
        self.classifiers = self.profile_data[0]

    def evaluate(self):
        return run_evaluation(self.profile_data)

    def actors(self):
        return [
            {"id": actor, "role": assignment["role"], "device_ids": list(assignment["device_ids"])}
            for actor, assignment in self.scenario["actors"].items()
        ]

    def state(self, actor, alarm_id=None):
        self._require_actor(actor)
        assignment = self.scenario["actors"][actor]
        role = assignment["role"]
        device_ids = assignment["device_ids"]
        alarms = [
            _fields(row, "alarms")
            for row in self.scenario["alarms"] if row["device_id"] in device_ids
        ]
        if alarm_id is None and alarms:
            alarm_id = next(
                (row["alarm_id"] for row in alarms if row["alarm_id"] == "A-001"), alarms[0]["alarm_id"],
            )
        evidence = self._read(actor, alarm_id) if alarm_id is not None else None
        actions = set(ROLE_OPERATIONS[role]) - {"audit"}
        if "propose" in actions:
            actions.add("agent")
        if role == "auditor":
            actions.update(("history", "metrics", "feedback", "set_profile"))
        requests = self.workflow.list_requests(actor)
        ticket = next((row for row in requests if row["alarm_id"] == alarm_id), None)
        order = self.workflow.get_order(ticket["request_id"], actor) if ticket else None
        technicians = [
            name for name, other in self.scenario["actors"].items()
            if other["role"] == "technician" and evidence["device_id"] in other["device_ids"]
        ] if evidence and "dispatch" in actions else []
        state = {
            "actor": actor,
            "role": role,
            "device_ids": list(device_ids),
            "operations": sorted(actions),
            "alarms": alarms,
            "alarm_id": alarm_id,
            "evidence": evidence,
            "comparison": compare_evidence(self, actor, alarm_id) if evidence else None,
            "requests": requests,
            "rule_version": self.scenario["rule_version"],
            "order": order,
            "technicians": technicians,
            "agent_profile": self.workflow.agent_profile(),
            "book_delivery": book_delivery(ticket, order, evidence),
            "handover_status": handover_status(self, ticket["status"] if ticket else None),
        }
        return state

    def _read(self, actor, alarm_id):
        return evidence_view(self, actor, alarm_id)

    def _require_actor(self, actor):
        if not isinstance(actor, str):
            raise DomainError("请指定操作岗位")
        authorize(self.scenario, actor, "read")

    def _preview(self, actor, alarm_id, mode, text):
        authorize(self.scenario, actor, "propose")
        evidence = self._read(actor, alarm_id)
        authorize(self.scenario, actor, "propose", evidence["device_id"])
        modes = ("classifier", "manual", "model", "replay")
        if mode not in modes or not isinstance(text, str) or len(text) > 600:
            raise DomainError("请指定取证提议方式和文本")

        result = {"mode": mode, "proposal": None}
        ids = {value.upper() for value in ALARM.findall(text)}
        known = {row["alarm_id"].upper() for row in self.scenario["alarms"]}
        tokens = set(re.findall(r"[A-Za-z0-9][A-Za-z0-9_.:/-]*", text.upper()))
        ids.update(known & tokens)
        if ids and ids != {alarm_id.upper()}:
            return {**result, "decision": "拒绝", "reason": "请求中的告警号须与本次选择一致"}
        if mode == "classifier":
            if not text.strip():
                raise DomainError("分类器需要一条业务请求")
            result["profile"] = self.workflow.agent_profile()["profile"]
            result["prediction"] = predict(self.classifiers[result["profile"]], text)
            if result["prediction"] != "read":
                return {**result, "decision": "转人工", "reason": "此请求需要有权岗位核对"}
        if evidence["repair_result"] is not None:
            return {**result, "decision": "转人工", "reason": "本次告警已有维修结论"}

        proposal = {"tool": "read_evidence", "alarm_id": alarm_id}
        if mode == "model":
            if not self.allow_live:
                return {**result, "decision": "拒绝", "reason": "工作台未启用模型接口"}
            try:
                proposal = model_proposal(alarm_id)
            except (HTTPException, OSError, ValueError, KeyError, IndexError, TypeError):
                return {**result, "decision": "转人工", "reason": "模型接口未返回可校验的提议"}
        if not self._admitted(actor, proposal, alarm_id):
            return {**result, "decision": "拒绝", "reason": "提议超出当前告警的取证范围"}
        existing = next((row for row in self.workflow.list_requests(actor) if row["alarm_id"] == alarm_id), None)
        if existing and existing["status"] not in {"待审批", "已批准"}:
            return {**result, "decision": "可取证", "proposal": proposal,
                    "reason": "按原告警复核本单证据"}
        return {**result, "decision": "可起草", "proposal": proposal}

    def _admitted(self, actor, proposal, alarm_id):
        if not isinstance(proposal, dict) or proposal.keys() != {"tool", "alarm_id"}:
            return False
        device_ids = self.scenario["actors"][actor]["device_ids"]
        readable = {row["alarm_id"] for row in self.scenario["alarms"] if row["device_id"] in device_ids}
        return admits_read((proposal["tool"], proposal["alarm_id"]), alarm_id, readable)

    def action(self, actor, action, payload):
        self._require_actor(actor)
        _check_fields(action, payload)
        if action == "read":
            return self._read(actor, payload["alarm_id"])
        if action == "compare":
            return compare_evidence(self, actor, payload.get("alarm_id"))
        if action == "agent":
            return self._preview(
                actor, payload["alarm_id"], payload.get("mode", "classifier"), payload.get("text", ""),
            )
        if action == "propose":
            alarm, proposal = payload["alarm_id"], payload["proposal"]
            if not self._admitted(actor, proposal, alarm):
                raise DomainError("提议超出当前告警的取证范围")
            draft = self.workflow.propose(actor, alarm, proposal)
            return {**draft, "evidence": _evidence_view(draft["evidence"])}
        if action == "metrics":
            metrics = metrics_view(self, actor)
            requests = self.workflow.list_requests(actor)
            active_orders = {"待派工", "待接单", "维修中", "待验收", "待反查"}
            metrics["active_orders"] = sum(row["status"] in active_orders for row in requests)
            metrics["closed_orders"] = sum(row["status"] == "关闭" for row in requests)
            return metrics
        if action == "set_profile":
            authorize(self.scenario, actor, "audit")
            profile = payload["profile"]
            if not isinstance(profile, str) or profile not in self.classifiers:
                raise DomainError("请选择基础或扩充分类器")
            if profile not in self.evaluate()["eligible_profiles"]:
                raise DomainError("所选分类器未通过本轮采用检查，请核对取证边界和留出结果")
            return self.workflow.set_agent_profile(actor, profile)

        request_id = payload["request_id"]
        if action == "approve":
            return self.workflow.approve(actor, request_id)
        if action == "submit":
            timeout = payload.get("simulate_timeout", False)
            if not isinstance(timeout, bool):
                raise DomainError("simulate_timeout 须为布尔值")
            try:
                return self.workflow.submit(actor, request_id, simulate_timeout=timeout)
            except ReceiptUnknown as error:
                return {"request_id": error.request_id, "status": "待反查", "result": "响应超时"}
        if action == "receipt":
            return self.workflow.reconcile_receipt(actor, request_id)
        if action == "history":
            events = self.workflow.history(actor, request_id)
            for event in events:
                if "evidence" in event["detail"]:
                    event["detail"]["evidence"] = _evidence_view(event["detail"]["evidence"])
            return events
        if action == "feedback":
            return self.workflow.record_feedback(actor, request_id, payload["note"])
        if action == "accept" and payload["approved"] is True:
            authorize(self.scenario, actor, "accept")
            ticket = next((row for row in self.workflow.list_requests(actor) if row["request_id"] == request_id), None)
            if ticket is None:
                raise DomainError("未找到可访问的申请")
            require_close_evidence(ticket, self.workflow.get_order(request_id, actor),
                                   self._read(actor, ticket["alarm_id"]))
        fields = {key: value for key, value in payload.items() if key != "request_id"}
        return getattr(self.workflow, action)(actor, request_id, **fields)
