"""Data, access rules and evidence for the simulated repair workflow."""

from hashlib import sha256
import json
from pathlib import Path
import re


class DomainError(ValueError):
    """The request or input violates a business rule."""


ROLE_OPERATIONS = {
    "operator": {"read", "propose", "receipt"},
    "supervisor": {"read", "approve", "receipt", "dispatch", "accept"},
    "executor": {"read", "submit", "receipt"},
    "auditor": {"read", "audit", "receipt"},
    "technician": {"read", "receipt", "perform"},
}

def _load_ontology():
    path = Path(__file__).with_name("ontology.json")
    try:
        ontology = json.loads(path.read_text(encoding="utf-8"))
        objects = {obj["name"]: obj for obj in ontology["objects"]}
        if len(objects) != len(ontology["objects"]):
            raise ValueError("业务对象名称重复")
        fields = {
            obj["collection"]: tuple(obj["required_fields"])
            for obj in objects.values() if "collection" in obj
        }
        if set(fields) != {"alarms", "observations", "repair_results"}:
            raise ValueError("场景记录集合不完整")
        if any("time" not in row or "source" not in row for row in fields.values()):
            raise ValueError("场景记录需要时点和来源")
        if not {"alarm_id", "device_id"}.issubset(fields["alarms"]):
            raise ValueError("告警需要告警号和设备号")

        joins = {}
        for relation in ontology["relations"]:
            source = objects[relation["source"]]
            target = objects[relation["target"]]
            key = relation.get("read_as")
            if key is None:
                continue
            collection = target["collection"]
            keys = tuple(relation["keys"])
            if (source.get("collection") != "alarms" or not keys or key in joins
                    or not set(keys).issubset(fields["alarms"])
                    or not set(keys).issubset(fields[collection])
                    or relation["latest_by"] not in fields[collection]):
                raise ValueError("告警取证关系不完整")
            joins[key] = {**relation, "collection": collection, "keys": keys}
        if {name: join["collection"] for name, join in joins.items()} != {
            "observation": "observations", "repair_result": "repair_results",
        }:
            raise ValueError("缺少观测或维修结论关系")
        observation = joins["observation"]
        repair_result = joins["repair_result"]
        if (observation["keys"] != ("device_id",) or observation.get("require_origin")
                or set(repair_result["keys"]) != {"alarm_id", "device_id"}
                or not repair_result.get("require_origin")
                or any(join["latest_by"] != "time" for join in joins.values())):
            raise ValueError("观测与维修结论的归属键或时点规则不符合约定")
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise DomainError("无法加载维修本体定义") from error
    return ontology, fields, joins


ONTOLOGY, RECORD_FIELDS, EVIDENCE_JOINS = _load_ontology()


def _record_key(record, fields):
    return tuple(record[field] for field in fields)


def load_scenario(path=None):
    path = Path(path) if path is not None else Path(__file__).with_name("scenario.json")
    try:
        scenario = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise DomainError(f"无法读取场景文件 {path}: {error}") from error

    version = scenario.get("rule_version") if isinstance(scenario, dict) else None
    if not isinstance(version, str) or not version.strip():
        raise DomainError("场景必须给出业务规则版本")
    actors = scenario.get("actors")
    if not isinstance(actors, dict):
        raise DomainError("场景必须给出角色和设备授权范围")
    for actor, entry in actors.items():
        role = entry.get("role") if isinstance(entry, dict) else None
        if (not isinstance(role, str) or role not in ROLE_OPERATIONS
                or not isinstance(entry.get("device_ids"), list)
                or not all(isinstance(item, str) for item in entry["device_ids"])):
            raise DomainError(f"账号 {actor} 的角色或设备范围不符合场景约定")
    for name, fields in RECORD_FIELDS.items():
        rows = scenario.get(name)
        if not isinstance(rows, list):
            raise DomainError(f"场景记录 {name} 应为列表")
        for row in rows:
            if (not isinstance(row, dict)
                    or not all(isinstance(row.get(field), str) and row[field] for field in fields)
                    or not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", row["time"])):
                raise DomainError(f"场景记录 {name} 缺少字段或时点格式有误")
    alarms = scenario["alarms"]
    if len({row["alarm_id"] for row in alarms}) != len(alarms):
        raise DomainError("同一告警编号在场景中只能出现一次")
    for relation in EVIDENCE_JOINS.values():
        if not relation.get("require_origin"):
            continue
        keys = relation["keys"]
        origins = {_record_key(alarm, keys) for alarm in alarms}
        if any(_record_key(row, keys) not in origins for row in scenario[relation["collection"]]):
            raise DomainError("维修结论必须能核对到原告警与设备")
    return scenario


def authorize(scenario, actor, operation, device_id=None):
    """Check the simulated actor's role and, when supplied, the device scope."""
    assignment = scenario["actors"].get(actor)
    if assignment is None or operation not in ROLE_OPERATIONS[assignment["role"]]:
        raise DomainError(f"账号 {actor} 无权执行 {operation}")
    if device_id is not None and device_id not in assignment["device_ids"]:
        raise DomainError(f"账号 {actor} 无权访问设备 {device_id}")


def validate_proposal(proposal, alarm_id):
    expected = {"tool": "read_evidence", "alarm_id": alarm_id}
    if not isinstance(proposal, dict) or proposal != expected:
        raise DomainError("模型提议须使用获准的只读工具和本次告警编号")
    return proposal


def read_evidence(scenario, alarm_id, actor):
    authorize(scenario, actor, "read")
    alarm = next((row for row in scenario["alarms"] if row["alarm_id"] == alarm_id), None)
    if alarm is None:
        raise DomainError("未找到可访问的告警")
    device_id = alarm["device_id"]
    try:
        authorize(scenario, actor, "read", device_id)
    except DomainError:
        raise DomainError("未找到可访问的告警") from None

    linked = {}
    for name, relation in EVIDENCE_JOINS.items():
        keys = relation["keys"]
        selected = _record_key(alarm, keys)
        latest_by = relation["latest_by"]
        record = max(
            (row for row in scenario[relation["collection"]] if _record_key(row, keys) == selected),
            key=lambda row: row[latest_by], default=None,
        )
        linked[name] = dict(record) if record is not None else None
    return {
        "device_id": device_id,
        "alarm": dict(alarm),
        **linked,
        "rule_version": scenario["rule_version"],
    }


def evidence_fingerprint(evidence):
    canonical = json.dumps(evidence, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return sha256(canonical.encode("utf-8")).hexdigest()
