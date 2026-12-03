"""Check and hand over the current persisted work order using the book examples."""

import re

from examples.ch05.closure_check.check_request import compare_ownership
from examples.ch11.ticket_handover.ticket_practice import handover
from repair_system.domain import DomainError


def _nonempty(value):
    return isinstance(value, str) and bool(value.strip())


def _close_check(ticket, order):
    request_id = ticket["request_id"]
    round_number = order["repair_round"]
    status = order["status"]
    shape_passed = (
        type(round_number) is int and round_number > 0
        and _nonempty(order["repaired_by"]) and _nonempty(order["repair_note"])
    )
    record_id = f"{order['work_order_id']}/repair/{round_number}" if shape_passed else None
    owner = order.get("request_id")
    owners = {record_id: (owner,) if _nonempty(owner) else ()} if record_id else {}
    pairs, mismatches = compare_ownership(request_id, (request_id,), owners)
    ownership_passed = owner == request_id and pairs == 1 and not mismatches
    ready = ownership_passed and status == "待验收"
    closed = (
        ownership_passed and status == "关闭" and order["acceptance_approved"] is True
        and _nonempty(order["accepted_by"]) and order["accepted_by"] != order["repaired_by"]
        and _nonempty(order["acceptance_note"])
    )
    if owner != request_id:
        reason = "工单的维修申请与当前申请不符"
    elif not shape_passed:
        reason = "本单尚无完整的维修记录"
    elif ready:
        reason = "本单维修记录归属一致，待主管验收"
    elif closed:
        reason = "本单维修记录归属一致，本轮验收通过"
    else:
        reason = "本单没有待确认的关单材料，请核对当前工单状态"
    return {
        "shape_passed": shape_passed,
        "comparable_pairs": pairs,
        "mismatches": [
            {"request_id": request, "requested_ticket": requested, "repair_record_id": record, "record_ticket": actual}
            for request, requested, record, actual in mismatches
        ],
        "ready_to_close": ready,
        "is_closed": closed,
        "reason": reason,
        "repair_record_id": record_id,
    }


def _validate_scope(ticket, evidence):
    view = evidence or {}
    alarm = view.get("alarm") or {}
    if ticket["alarm_id"] != alarm.get("alarm_id") or ticket["device_id"] != view.get("device_id"):
        raise DomainError("关单材料须与当前告警和设备一致")


def _inline_note(text):
    return re.sub(r"([\\`*_{}\[\]<>|])", r"\\\1", " ".join(text.splitlines()))


def _work_order_handover(ticket, order, check):
    order_id = order["work_order_id"]
    status = order["status"]
    assignee = order["assigned_to"]
    actions = {
        "待派工": "请主管指定有设备权限的维修员",
        "待接单": f"请维修员 {assignee} 接单",
        "维修中": f"请维修员 {assignee} 完成本轮维修并提交记录",
        "待验收": "请主管核对本轮维修记录并给出验收结论",
        "关闭": "本单已完成，复核时可对照维修记录和验收意见",
    }
    next_step = actions.get(status, "请核对本单状态及关单材料")
    facts = []
    if record_id := check["repair_record_id"]:
        facts.append(f"维修记录 {record_id}，维修员 {order['repaired_by']}，{_inline_note(order['repair_note'])}")
        if order["acceptance_approved"] is not None and _nonempty(order["acceptance_note"]):
            decision = "通过" if order["acceptance_approved"] else "退回"
            facts.append(f"本轮验收{decision}，主管 {order['accepted_by']}，{_inline_note(order['acceptance_note'])}")
    result = {
        "工单": [{
            "单号": order_id,
            "设备号": ticket["device_id"],
            "事项": "告警维修",
            "处理状态": status,
            "依据": {"处理状态": [order_id], "设备号": [ticket["request_id"]]},
            "本单证据": facts,
        }],
        "设备": {},
        "待核": [next_step] if status != "关闭" else [],
    }
    return {
        "markdown": handover(
            result, title="维修工单交接", summary=f"告警 {ticket['alarm_id']}，维修申请 {ticket['request_id']}。",
            footer=next_step + "。" if status == "关闭" else None,
        ),
        "next_step": next_step,
        "source": "examples/ch11/ticket_handover/ticket_practice.py",
    }


def book_delivery(ticket, order, evidence):
    """Project closure evidence and a handover card without modifying the order."""
    if ticket is None or not order or not _nonempty(order.get("work_order_id")):
        return None
    _validate_scope(ticket, evidence)
    check = _close_check(ticket, order)
    return {
        "alarm_id": ticket["alarm_id"],
        "request_id": ticket["request_id"],
        "work_order_id": order["work_order_id"],
        "repair_round": order["repair_round"],
        "closure_check": check,
        "handover": _work_order_handover(ticket, order, check) if order.get("request_id") == ticket["request_id"] else None,
    }


def require_close_evidence(ticket, order, evidence):
    """Check evidence before approved acceptance, allowing an exact accept retry."""
    delivery = book_delivery(ticket, order, evidence)
    if delivery is None:
        raise DomainError("本单尚无已确认的维修工单")
    check = delivery["closure_check"]
    if not (check["ready_to_close"] or check["is_closed"]):
        raise DomainError(check["reason"])
    return check
