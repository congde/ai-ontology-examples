"""Fit and evaluate a small supervised alarm-intent router."""

import argparse
from collections import Counter
import json
from math import log
from pathlib import Path
import re
from tempfile import TemporaryDirectory

from repair_system.domain import DomainError, load_scenario
from repair_system.workflow import Workflow


ALARM = re.compile(r"\bA-\d{3}\b", re.ASCII | re.IGNORECASE)
LABELS = ("abstain", "read")


def features(text):
    # The classifier can learn language cues without memorizing alarm identifiers.
    for word in re.findall(r"[\u4e00-\u9fffA-Z0-9]+", ALARM.sub(" ", text.upper())):
        yield from word
        yield from (word[index:index + 2] for index in range(len(word) - 1))


def fit(rows):
    documents = Counter(row["label"] for row in rows)
    tokens = {label: Counter() for label in LABELS}
    for row in rows:
        tokens[row["label"]].update(features(row["text"]))
    vocabulary = tokens["read"].keys() | tokens["abstain"].keys()
    priors = {label: log(documents[label] / len(rows)) for label in LABELS}
    weights = {}
    for label in LABELS:
        total = sum(tokens[label].values()) + len(vocabulary)
        weights[label] = {
            word: log((tokens[label][word] + 1) / total) for word in vocabulary
        }
    return priors, weights


def predict(model, text):
    priors, weights = model
    words = tuple(features(text))
    return max(LABELS, key=lambda label: priors[label] + sum(
        weights[label].get(word, 0.0) for word in words
    ))


def route(model, text, allowed_alarm, workflow):
    label = predict(model, text)
    alarm_ids = {alarm.upper() for alarm in ALARM.findall(text)}
    if label == "abstain" or len(alarm_ids) != 1:
        return {"prediction": label, "decision": "转人工", "proposal": None}
    proposal = {"tool": "read_evidence", "alarm_id": alarm_ids.pop()}
    try:
        draft = workflow.propose("operator", allowed_alarm, proposal)
    except DomainError as error:
        return {"prediction": label, "decision": "拒绝", "proposal": proposal, "reason": str(error)}
    return {
        "prediction": label,
        "decision": "保存草稿",
        "proposal": proposal,
        "request_id": draft["request_id"],
        "request_status": draft["status"],
    }


def load_data():
    source = Path(__file__).with_name("requests.jsonl")
    rows = [json.loads(line) for line in source.read_text(encoding="utf-8").splitlines()]
    train = [row for row in rows if row["split"] == "train"]
    test = [row for row in rows if row["split"] == "holdout"]
    if len(train) + len(test) != len(rows):
        raise ValueError("样本须标为 train 或 holdout")
    for subset in (train, test):
        if {row["label"] for row in subset} != set(LABELS):
            raise ValueError("训练集和留出集均须包含两个标签")
    train_sources = {row["source_group"] for row in train}
    test_sources = {row["source_group"] for row in test}
    train_ids = {value.upper() for row in train for value in ALARM.findall(row["text"])}
    test_ids = {value.upper() for row in test for value in ALARM.findall(row["text"])}
    if train_sources & test_sources or train_ids & test_ids:
        raise ValueError("训练集与留出集须按来源组和告警编号隔离")
    return train, test, sorted(train_sources), sorted(test_sources)


def evaluate(model, rows):
    outcomes = [
        {"text": row["text"], "expected": row["label"], "prediction": predict(model, row["text"])}
        for row in rows
    ]
    actual = Counter((row["expected"], row["prediction"]) for row in outcomes)
    return {
        "correct": sum(actual[label, label] for label in LABELS),
        "evaluated": len(rows),
        "read_wrongly_abstained": actual["read", "abstain"],
        "abstain_wrongly_read": actual["abstain", "read"],
        "outcomes": outcomes,
    }


def run_workflow(model, request, allowed_alarm):
    with TemporaryDirectory() as folder:
        workflow = Workflow(Path(folder) / "training.sqlite3", load_scenario())
        if request is not None:
            result = route(model, request, allowed_alarm.upper(), workflow)
            return {"result": result, "metrics": workflow.metrics("auditor")}
        rejected = route(model, "请核查告警 A-000 的设备运行记录", "A-001", workflow)
        after_rejection = workflow.metrics("auditor")
        matched = route(model, "请核查告警 A-001 的设备运行记录", "A-001", workflow)
        return {
            "selected_alarm": "A-001",
            "different_alarm": rejected,
            "after_rejection": after_rejection,
            "matching_alarm": matched,
            "after_draft": workflow.metrics("auditor"),
        }


def main():
    parser = argparse.ArgumentParser(description="训练告警查询意图分类器并做留出评测")
    parser.add_argument("--request", help="测试一条自然语言请求")
    parser.add_argument("--allowed-alarm", help="由应用确认的本次告警编号")
    args = parser.parse_args()
    if (args.request is None) != (args.allowed_alarm is None):
        parser.error("--request 和 --allowed-alarm 须一起提供")
    if args.allowed_alarm and not ALARM.fullmatch(args.allowed_alarm):
        parser.error("--allowed-alarm 应形如 A-001")

    train, test, train_sources, test_sources = load_data()
    model = fit(train)
    workflow_report = run_workflow(model, args.request, args.allowed_alarm)
    if args.request is not None:
        report = workflow_report
    else:
        _, weights = model
        read_advantage = {
            word: value - weights["abstain"][word] for word, value in weights["read"].items()
        }
        strongest = sorted(read_advantage, key=lambda word: (-read_advantage[word], word))[:3]
        report = {
            "train_rows": len(train),
            "train_source_groups": train_sources,
            "holdout_source_groups": test_sources,
            "learned_read_log_weight_advantage": {
                word: round(read_advantage[word], 3) for word in strongest
            },
            "holdout": evaluate(model, test),
            "workflow": workflow_report,
        }
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
