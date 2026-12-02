import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from repair_system.domain import DomainError, load_scenario

parser = argparse.ArgumentParser()
parser.add_argument("device_id", help="填入维修结论的设备编号")
args = parser.parse_args()
data = load_scenario()
data["repair_results"][0]["device_id"] = args.device_id
with TemporaryDirectory() as folder:
    copy_path = Path(folder) / "wrong-device.json"
    copy_path.write_text(
        json.dumps(data, ensure_ascii=False), encoding="utf-8"
    )
    try:
        verified = load_scenario(copy_path)
    except DomainError as error:
        raise SystemExit(str(error)) from None
    else:
        print(verified["rule_version"])
