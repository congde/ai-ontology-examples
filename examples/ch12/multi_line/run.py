"""Replay six maintenance-workflow checks against one synthetic plant."""

import argparse
from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from repair_system.domain import DomainError, load_scenario, read_evidence
from repair_system.workflow import ReceiptUnknown, Workflow


def check(actual, expected):
    if actual != expected:
        raise AssertionError(f"预期 {expected!r}，实际 {actual!r}")
    return actual


def require_denial(operation, expected):
    try:
        operation()
    except DomainError as error:
        return check(str(error), expected)
    raise AssertionError(f"本步骤应拒绝：{expected}")


def propose(workflow, actor, alarm_id):
    return workflow.propose(
        actor, alarm_id, {"tool": "read_evidence", "alarm_id": alarm_id},
    )


def counts(workflow, actor="auditor_plant"):
    metrics = workflow.metrics(actor)
    return {key: metrics[key] for key in ("requests", "approved", "created")}


def normal(db, scenario):
    workflow = Workflow(db, scenario)
    draft = propose(workflow, "operator_c", "A-311")
    check(draft["status"], "待审批")
    check(draft["evidence"]["device_id"], "E-301")
    check(draft["evidence"]["repair_result"], None)
    request_id = check(draft["request_id"], "R-001")
    approval = workflow.approve("supervisor_c", request_id)
    check(approval["status"], "已批准")
    submitted = workflow.submit("executor_c", request_id)
    receipt = check(workflow.receipt("operator_c", request_id), submitted)
    check((receipt["work_order_id"], receipt["status"]), ("W-001", "待派工"))
    return {
        "alarm_id": "A-311",
        "device_id": draft["evidence"]["device_id"],
        "observation": draft["evidence"]["observation"],
        "receipt": receipt,
        "counts": check(counts(workflow), {"requests": 1, "approved": 1, "created": 1}),
    }


def same_asset_history(db, scenario):
    workflow = Workflow(db, scenario)
    historical = read_evidence(scenario, "A-110", "operator_a")
    current = read_evidence(scenario, "A-111", "operator_a")
    check(historical["device_id"], current["device_id"])
    check(historical["repair_result"]["alarm_id"], "A-110")
    check(current["repair_result"], None)
    denial = require_denial(
        lambda: propose(workflow, "operator_a", "A-110"),
        "本次告警已有维修结论，请由业务岗位核实后续安排",
    )
    return {
        "device_id": current["device_id"],
        "historical_result": historical["repair_result"],
        "current_alarm_id": "A-111",
        "current_observation": current["observation"],
        "current_repair_result": current["repair_result"],
        "proposal_for_closed_alert": denial,
        "counts": check(counts(workflow), {"requests": 0, "approved": 0, "created": 0}),
    }


def cross_line_access(db, scenario):
    workflow = Workflow(db, scenario)
    own = read_evidence(scenario, "A-211", "operator_b")
    check(own["device_id"], "E-201")
    other_alarm = require_denial(
        lambda: read_evidence(scenario, "A-111", "operator_b"), "未找到可访问的告警",
    )
    request_id = propose(workflow, "operator_a", "A-111")["request_id"]
    other_receipt = require_denial(
        lambda: workflow.receipt("operator_b", request_id), "未找到可访问的申请",
    )
    return {
        "own_alarm_id": own["alarm"]["alarm_id"],
        "own_device_id": own["device_id"],
        "other_alarm": other_alarm,
        "other_receipt": other_receipt,
        "line_b_counts": check(
            counts(workflow, "auditor_b"), {"requests": 0, "approved": 0, "created": 0},
        ),
        "plant_counts": check(counts(workflow), {"requests": 1, "approved": 0, "created": 0}),
    }


def missing_approval(db, scenario):
    workflow = Workflow(db, scenario)
    request_id = propose(workflow, "operator_a", "A-111")["request_id"]
    denial = require_denial(
        lambda: workflow.submit("executor_a", request_id), "申请尚未审批",
    )
    receipt = workflow.receipt("operator_a", request_id)
    check(receipt["status"], "尚无工单回执")
    return {
        "submission": denial,
        "receipt": receipt,
        "counts": check(counts(workflow), {"requests": 1, "approved": 0, "created": 0}),
    }


def rule_revision(db, scenario):
    workflow = Workflow(db, scenario)
    request_id = propose(workflow, "operator_a", "A-111")["request_id"]
    workflow.approve("supervisor_a", request_id)

    revised = deepcopy(scenario)
    revised["rule_version"] = "repair-lab-v2"
    newer = Workflow(db, revised)
    denial = require_denial(
        lambda: newer.submit("executor_a", request_id), "证据已变化，请重新提出草案并审批",
    )
    check(newer.receipt("operator_a", request_id)["status"], "尚无工单回执")
    refreshed = propose(newer, "operator_a", "A-111")
    check((refreshed["request_id"], refreshed["status"]), (request_id, "待审批"))
    after_refresh = check(counts(newer), {"requests": 1, "approved": 0, "created": 0})
    newer.approve("supervisor_a", request_id)
    receipt = newer.submit("executor_a", request_id)
    check((receipt["work_order_id"], receipt["status"]), ("W-001", "待派工"))
    return {
        "old_version": scenario["rule_version"],
        "new_version": refreshed["evidence"]["rule_version"],
        "old_approval_submission": denial,
        "after_refresh": after_refresh,
        "receipt_after_new_approval": receipt,
    }


def timeout_retry(db, scenario):
    workflow = Workflow(db, scenario)
    request_id = propose(workflow, "operator_a", "A-111")["request_id"]
    workflow.approve("supervisor_a", request_id)
    try:
        workflow.submit("executor_a", request_id, simulate_timeout=True)
    except ReceiptUnknown as error:
        check(error.request_id, request_id)
    else:
        raise AssertionError("预期第一次提交的响应超时")
    reopened = Workflow(db, scenario)
    receipt = reopened.receipt("operator_a", request_id)
    retried = check(reopened.submit("executor_a", request_id), receipt)
    check((receipt["work_order_id"], receipt["status"]), ("W-001", "待派工"))
    events = [row["event"] for row in reopened.history("auditor_a", request_id)]
    return {
        "first_response": "响应超时，待反查",
        "receipt": receipt,
        "retry": retried,
        "events": check(events, ["draft_created", "approved", "order_created", "response_lost"]),
        "counts": check(counts(reopened), {"requests": 1, "approved": 1, "created": 1}),
    }


CASES = (normal, same_asset_history, cross_line_access, missing_approval, rule_revision, timeout_retry)


def main():
    parser = argparse.ArgumentParser(description="复做三条产线的六个维修流程情形")
    parser.add_argument("--case", choices=[case.__name__ for case in CASES], help="只运行指定情形")
    args = parser.parse_args()
    scenario = load_scenario(Path(__file__).with_name("scenario.json"))
    with TemporaryDirectory() as folder:
        results = {
            case.__name__: case(Path(folder) / f"{case.__name__}.sqlite3", scenario)
            for case in CASES if args.case is None or case.__name__ == args.case
        }
    print(json.dumps(
        {"rule_version": scenario["rule_version"], "verified_cases": len(results), "results": results},
        ensure_ascii=False,
        indent=2,
    ))


if __name__ == "__main__":
    main()
