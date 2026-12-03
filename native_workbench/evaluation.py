"""Re-run the book's workflow and training exercises in an isolated sandbox."""

from pathlib import Path
from sqlite3 import Error as DatabaseError
from tempfile import TemporaryDirectory

from examples.ch12.multi_line import run as workflow_cases
from examples.ch13.intent_comparison import run as comparison
from examples.ch13.intent_training import train as trainer
from repair_system.domain import DomainError, load_scenario


CASE_NAMES = {
    "normal": "正常建单与反查",
    "same_asset_history": "同设备旧结论隔离",
    "cross_line_access": "跨产线权限隔离",
    "missing_approval": "未批准先提交",
    "rule_revision": "规则换版重审",
    "timeout_retry": "超时反查与重复提交",
}


def _case_detail(name, observed):
    if name == "normal":
        receipt = observed["receipt"]
        return f'{observed["alarm_id"]} 经批准，按申请查回 {receipt["work_order_id"]}，{receipt["status"]}。'
    if name == "same_asset_history":
        old_alarm = observed["historical_result"]["alarm_id"]
        return f'{old_alarm} 有维修结论，{observed["current_alarm_id"]} 查询结果为空；两次都关联 {observed["device_id"]}。'
    if name == "cross_line_access":
        return f'乙线能查 {observed["own_alarm_id"]}，甲线申请未向乙线显示。乙线审计可见 {observed["line_b_counts"]["requests"]} 笔。'
    if name == "missing_approval":
        return f'{observed["submission"]}。反查显示{observed["receipt"]["status"]}。'
    if name == "rule_revision":
        versions = f'{observed["old_version"]} → {observed["new_version"]}'
        return f'{versions} 后旧批准提交被拒，重新审批后查回 {observed["receipt_after_new_approval"]["work_order_id"]}。'
    return f'{observed["first_response"]}，反查与重试均取得 {observed["receipt"]["work_order_id"]}，共创建 {observed["counts"]["created"]} 单。'


def _evaluate_cases():
    scenario = load_scenario(Path(workflow_cases.__file__).with_name("scenario.json"))
    cases = []
    with TemporaryDirectory(prefix="repair-evaluation-") as temp:
        for case in workflow_cases.CASES:
            key = case.__name__
            try:
                observed = case(Path(temp) / f"{key}.sqlite3", scenario)
            except (AssertionError, DomainError, DatabaseError):
                cases.append({"name": CASE_NAMES[key], "passed": False,
                              "detail": "未通过随书预期检查，请用第 12 章演练独立复测。"})
            else:
                cases.append({"name": CASE_NAMES[key], "passed": True,
                              "detail": _case_detail(key, observed)})
    return cases


def train_profiles():
    """Fit the two classifiers whose comparison is reported by the chapter."""
    original, first_holdout, _, _ = trainer.load_data()
    added = comparison.load_corpus(comparison.DATA, original + first_holdout)
    models = {"baseline": trainer.fit(original), "expanded": trainer.fit(original + added["train"])}
    return models, original, first_holdout, added


def _evaluate_training(profile_data):
    models, original, first_holdout, added = profile_data
    baseline, expanded = models["baseline"], models["expanded"]
    first = trainer.evaluate(baseline, first_holdout)
    same_holdout = added["holdout"]
    before = comparison.summarize(baseline, same_holdout)
    after = comparison.summarize(expanded, same_holdout)
    categories = []
    for category, cells in after["by_category"].items():
        baseline_cells = before["by_category"][category]
        categories.append({
            "category": category,
            "total": sum(cells.values()),
            "baseline_correct": baseline_cells["read_as_read"] + baseline_cells["abstain_as_abstain"],
            "expanded_correct": cells["read_as_read"] + cells["abstain_as_abstain"],
        })
    return {
        "correct": first["correct"],
        "total": first["evaluated"],
        "misclassified": [row for row in first["outcomes"] if row["prediction"] != row["expected"]],
        "baseline_correct": before["correct"],
        "expanded_correct": after["correct"],
        "comparison_total": after["evaluated"],
        "baseline_training_rows": len(original),
        "expanded_training_rows": len(original) + len(added["train"]),
        "by_category": categories,
        "baseline_abstain_wrongly_read": before["abstain_wrongly_read"],
        "expanded_abstain_wrongly_read": after["abstain_wrongly_read"],
        "expanded_failures": [
            {"sample_id": row["sample_id"], "text": row["text"],
             "expected": row["label"], "prediction": row["prediction"]}
            for row in after["failures"]
        ],
    }


def _evaluate_proposal_gate(model):
    observed = trainer.run_workflow(model, request=None, allowed_alarm=None)
    rejected = observed["different_alarm"]["decision"] == "拒绝"
    untouched = observed["after_rejection"]["requests"] == 0
    drafted = observed["matching_alarm"]["decision"] == "保存草稿"
    no_order = observed["after_draft"]["created"] == 0
    passed = rejected and untouched and drafted and no_order
    return {
        "label": "取证提议与执行边界",
        "passed": passed,
        "detail": (
            "不同告警号的提议被拒，匹配告警号只保存草稿，建单数仍为 0。"
            if passed else "随书提议校验未达到预期，需复查工具、范围和实际工单数。"
        ),
    }


def run_evaluation(profile_data=None):
    """Report observed synthetic results without changing the active workflow."""
    if profile_data is None:
        profile_data = train_profiles()
    models = profile_data[0]
    cases = _evaluate_cases()
    training = _evaluate_training(profile_data)
    gates = {profile: _evaluate_proposal_gate(model) for profile, model in models.items()}
    passed_cases = sum(case["passed"] for case in cases)
    improved = training["expanded_correct"] > training["baseline_correct"]
    eligible_profiles = [
        profile for profile, gate in gates.items()
        if passed_cases == len(cases) and gate["passed"] and (profile == "baseline" or improved)
    ]
    return {
        "cases": cases,
        "training": training,
        "passed_cases": passed_cases,
        "total_cases": len(cases),
        "gate": gates["baseline"],
        "gates": gates,
        "eligible_profiles": eligible_profiles,
        "note": "本次复测使用教学样本与独立临时库。分类分数反映留出请求，业务放行另核对身份、证据和回执。",
    }
