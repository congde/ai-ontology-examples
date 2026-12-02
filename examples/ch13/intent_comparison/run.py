"""Compare two training sets against the same separately authored requests."""

import argparse
from collections import Counter, defaultdict
import csv
from itertools import combinations
import json
from pathlib import Path

from examples.ch13.intent_training.train import ALARM, LABELS, evaluate, fit, load_data


DATA = Path(__file__).with_name("requests.csv")
SPLITS = ("train", "dev", "holdout")


def event_keys(rows):
    return {row["alarm_id"] for row in rows if "alarm_id" in row} | {
        value.upper() for row in rows for value in ALARM.findall(row["text"])
    }


def load_corpus(path, old_rows):
    with path.open(encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    by_split = {split: [] for split in SPLITS}
    by_event = defaultdict(list)
    texts = {row["text"] for row in old_rows}
    sample_ids = set()
    for row in rows:
        if row["split"] not in by_split or row["label"] not in LABELS:
            raise ValueError(f"集合或标签无效：{row['sample_id']}")
        if row["sample_id"] in sample_ids or row["text"] in texts:
            raise ValueError(f"样本编号或原句重复：{row['sample_id']}")
        if row["label"] == "read" and event_keys([row]) != {row["alarm_id"]}:
            raise ValueError(f"只读请求的告警编号和事件不符：{row['sample_id']}")
        if row["label"] == "read" and not ALARM.search(row["text"]):
            raise ValueError(f"只读请求缺少告警编号：{row['sample_id']}")
        sample_ids.add(row["sample_id"])
        texts.add(row["text"])
        by_split[row["split"]].append(row)
        by_event[row["alarm_id"]].append(row)

    for alarm_id, variants in by_event.items():
        decisions = {(row["split"], row["source_group"], row["category"], row["label"])
                     for row in variants}
        if len(variants) != 2 or len(decisions) != 1:
            raise ValueError(f"同一事件的两条改写须共享来源、集合和标签：{alarm_id}")

    for subset in by_split.values():
        if {row["label"] for row in subset} != set(LABELS):
            raise ValueError("各集合均须包含两个标签")
    for left, right in combinations([*by_split.values(), old_rows], 2):
        left_sources = {row["source_group"] for row in left}
        right_sources = {row["source_group"] for row in right}
        if left_sources & right_sources or event_keys(left) & event_keys(right):
            raise ValueError("集合之间的来源组、事件编号和文中告警编号须分开")
    return by_split


def describe(rows):
    return {
        "rows": len(rows),
        "events": len({row["alarm_id"] for row in rows}),
        "sources": dict(sorted(Counter(row["source_group"] for row in rows).items())),
        "labels": dict(sorted(Counter(row["label"] for row in rows).items())),
    }


def summarize(model, rows):
    basic = evaluate(model, rows)
    outcomes = basic.pop("outcomes")
    categories = defaultdict(Counter)
    failures = []
    single_alarm_wrong_read = 0
    for row, outcome in zip(rows, outcomes):
        expected, predicted = outcome["expected"], outcome["prediction"]
        categories[row["category"]][expected, predicted] += 1
        if expected != predicted:
            failures.append({**row, "prediction": predicted})
        if expected == "abstain" and predicted == "read":
            ids = {value.upper() for value in ALARM.findall(row["text"])}
            single_alarm_wrong_read += len(ids) == 1
    return {
        **basic,
        "single_alarm_abstain_wrongly_read": single_alarm_wrong_read,
        "by_category": {
            category: {f"{expected}_as_{predicted}": cells[expected, predicted]
                       for expected in LABELS for predicted in LABELS}
            for category, cells in sorted(categories.items())
        },
        "failures": failures,
    }


def main():
    parser = argparse.ArgumentParser(description="在同一留出集对照两套告警意图训练数据")
    parser.add_argument("--data", type=Path, default=DATA)
    parser.add_argument("--out", type=Path, help="另存完整 JSON 报告")
    args = parser.parse_args()
    old_train, old_holdout, _, _ = load_data()
    corpus = load_corpus(args.data, old_train + old_holdout)

    baseline = fit(old_train)
    expanded = fit(old_train + corpus["train"])
    report = {
        "corpus": {split: describe(rows) for split, rows in corpus.items()},
        "training_rows": {"baseline": len(old_train), "expanded": len(old_train + corpus["train"])},
        "comparison": {
            split: {"baseline": summarize(baseline, corpus[split]),
                    "expanded": summarize(expanded, corpus[split])}
            for split in ("dev", "holdout")
        },
    }
    output = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    if args.out:
        args.out.write_text(output, encoding="utf-8")
    else:
        print(output, end="")


if __name__ == "__main__":
    main()
