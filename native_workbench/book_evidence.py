"""Connect the book's evidence, handover rule and metric examples to live case state."""

from examples.ch03.compare import classify
from repair_system.domain import (
    EVIDENCE_JOINS,
    ONTOLOGY,
    RECORD_FIELDS,
    authorize,
    evidence_fingerprint,
    read_evidence,
)


OPEN_STATES = frozenset({"待审批", "已批准", "待反查", "待派工", "待接单", "维修中", "待验收"})
KNOWN_STATES = OPEN_STATES | {"关闭"}


def _lineage_row(kind, label, record, keys, *, latest_by=None):
    return {
        "kind": kind,
        "label": label,
        "keys": keys,
        "latest_by": latest_by,
        "matched": record is not None,
        "time": record["time"] if record is not None else None,
        "source": record["source"] if record is not None else None,
    }


def evidence_view(workbench, actor, alarm_id):
    """Return the records and explain how the actual ontology selected each of them."""
    evidence = read_evidence(workbench.scenario, alarm_id, actor)
    alarm = evidence["alarm"]
    lineage = [_lineage_row("alarm", "按告警号定位", alarm, {"alarm_id": alarm["alarm_id"]})]
    fields = {"alarm": RECORD_FIELDS["alarms"]}
    for name, relation in EVIDENCE_JOINS.items():
        fields[name] = RECORD_FIELDS[relation["collection"]]
        key_values = {key: alarm[key] for key in relation["keys"]}
        lineage.append(_lineage_row(
            name, relation["label"], evidence[name], key_values, latest_by=relation["latest_by"],
        ))
    records = {
        name: {field: evidence[name][field] for field in names} if evidence[name] is not None else None
        for name, names in fields.items()
    }
    return {
        **records,
        "device_id": evidence["device_id"],
        "rule_version": evidence["rule_version"],
        "lineage": lineage,
        "conclusion_status": "已查到本次维修结论" if records["repair_result"] is not None else "未查到本次维修结论",
        "evidence_fingerprint": evidence_fingerprint(evidence),
    }


def compare_evidence(workbench, actor, alarm_id=None):
    """Compare the selected alert with an earlier alert for its authorized device."""
    scenario = workbench.scenario
    authorize(scenario, actor, "read")
    devices = scenario["actors"][actor]["device_ids"]
    visible = [row for row in scenario["alarms"] if row["device_id"] in devices]
    views = []
    if alarm_id is not None or visible:
        if alarm_id is None:
            alarm_id = next((row["alarm_id"] for row in visible if row["alarm_id"] == "A-001"),
                            max(visible, key=lambda row: (row["time"], row["alarm_id"]))["alarm_id"])
        selected = evidence_view(workbench, actor, alarm_id)
        earlier = [row for row in visible if row["device_id"] == selected["device_id"]
                   and row["time"] < selected["alarm"]["time"]]
        if earlier:
            ch01_previous = next((row for row in earlier if row["alarm_id"] == "A-000"), None)
            previous = ch01_previous if alarm_id == "A-001" and ch01_previous else max(
                earlier, key=lambda row: (row["time"], row["alarm_id"]),
            )
            views.append(evidence_view(workbench, actor, previous["alarm_id"]))
        views.append(selected)

    observations = [view["observation"] for view in views]
    return {
        "alarms": views,
        "rule_version": scenario["rule_version"],
        "same_device": views[0]["device_id"] == views[1]["device_id"] if len(views) == 2 else None,
        "same_observation": observations[0] == observations[1] if len(views) == 2 and all(observations) else None,
    }


def handover_status(workbench, status):
    """Use the chapter's shared classification rule on maintenance states."""
    version = workbench.scenario["rule_version"]
    judgment = "尚无申请" if status is None else classify(status, (version, KNOWN_STATES, OPEN_STATES))
    return {"status": status, "judgment": judgment, "rule_version": version}


def metrics_view(workbench, actor):
    """Return scoped work-order counts with their ontology definition."""
    counts = workbench.workflow.metrics(actor)
    metric = next(item for item in ONTOLOGY["metrics"] if item["label"] == "建单率")
    return {
        **counts,
        "definition": metric["definition"],
        "scope": metric["scope"],
        "device_ids": list(workbench.scenario["actors"][actor]["device_ids"]),
    }
