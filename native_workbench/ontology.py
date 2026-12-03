"""Expose the workflow's loaded ontology in the workbench."""

from repair_system.domain import ONTOLOGY


def describe_ontology(scenario):
    """Describe the objects and decisions used with the selected scenario."""
    return {
        "version": scenario["rule_version"],
        "title": ONTOLOGY["title"],
        "objects": [
            {key: obj[key] for key in ("name", "label", "key", "source", "description")}
            for obj in ONTOLOGY["objects"]
        ],
        "relations": [
            {"source": rel["source"], "target": rel["target"], "label": rel["label"],
             "keys": list(rel["keys"])}
            for rel in ONTOLOGY["relations"]
        ],
        "actions": [dict(action) for action in ONTOLOGY["actions"]],
        "metrics": [dict(metric) for metric in ONTOLOGY["metrics"]],
    }
