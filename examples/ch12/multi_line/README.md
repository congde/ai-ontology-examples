# 三条产线的维修工单演练

在 `repair_system/` 和 `examples/` 的共同上级目录运行。建议使用 Python 3.12。程序使用本地教学数据和标准库。

```text
python -X utf8 -m examples.ch12.multi_line.run
python -X utf8 -m examples.ch12.multi_line.run --case rule_revision
```

第一条命令应返回 `verified_cases: 6`。每个情形用独立临时数据库，申请和工单从 `R-001`、`W-001` 重新编号。第二条命令只验规则换版。其他情形可用下表的英文名称单独运行。

## 演练材料

`scenario.json` 含 3 台设备、6 条告警、6 条观测和 3 份维修结论。三条线各有值班员、主管、执行员、审计员。账号名后缀 `a`、`b`、`c` 对应甲、乙、丙线。另有工厂审计员 `auditor_plant`，具备三台设备的审计范围。

| 设备 | 前一次告警及维修结论 | 当前告警 | 最新设备观测 |
| --- | --- | --- | --- |
| 甲线数控加工中心 `E-101` | `A-110`，08:15 冷却液流量低。08:39 清洗滤网后流量恢复 | `A-111`，09:00 主轴振动 | 09:12 运行中 |
| 乙线输送段 `E-201` | `A-210`，08:28 送料速度异常。08:40 复紧编码器接头后速度恢复 | `A-211`，09:14 皮带偏移 | 09:16 停机 |
| 丙线包装机 `E-301` | `A-310`，08:43 封口温度低。08:57 更换加热组件后温度恢复 | `A-311`，09:22 供膜张力异常 | 09:25 检查中 |

每条告警、设备观测、维修结论各有来源标识。按告警取证时，程序沿设备号找该设备在场景中的最新观测，按告警号和设备号一起核对维修结论。交班时可并列引用两种记录，当前告警的维修结论须另取本次凭据。

这项关系校验沿用第 1.1.1 节的初始单线场景。以下命令分别将 E-002 和 E-001 填入 A-000 维修结论的临时副本。第一次报告设备与告警不对应，第二次打印 `repair-v1`。

```text
python -X utf8 -m examples.ch12.multi_line.check_link E-002
python -X utf8 -m examples.ch12.multi_line.check_link E-001
```

| 情形 | 要核对的结果 |
| --- | --- |
| `normal` | 丙线从 `A-311` 建立 `R-001`，经本线主管批准，查回 `W-001` 待派工。三项计数依次为 1、1、1。 |
| `same_asset_history` | `A-110` 和 `A-111` 同属 `E-101`，只有前一次告警有结论。对已有结论的 `A-110` 再提申请会被拒绝。三项计数均为 0。 |
| `cross_line_access` | 乙线值班员可查 `A-211`，无法查询甲线的 `A-111` 和对应申请。乙线审计只见 0 份申请，工厂审计看得到甲线的 1 份草稿。 |
| `missing_approval` | 执行岗提前提交，返回“申请尚未审批”。`R-001` 有草稿，回执仍显示“尚无工单回执”。 |
| `rule_revision` | 版本从 `repair-lab-v1` 变到 `repair-lab-v2`，旧批准不能用于提交。同号重新起草后审批数为 0，主管重新批准才取得回执。 |
| `timeout_retry` | 首次提交后响应超时，重开数据库按申请号查回 `W-001`。重试返回同一张单，创建事件只出现一次。 |

三项计数依次为申请数 `requests`、已审批申请数 `approved`、已建单申请数 `created`。

## 分角色操作

第一次使用一个新的数据库文件名。以下操作沿甲线的 `A-111` 办理，保持每条命令使用同一数据库。

```text
python -X utf8 -m repair_system --scenario examples/ch12/multi_line/scenario.json --db repair_lab_walkthrough.sqlite3 read --actor operator_a --alarm A-110
python -X utf8 -m repair_system --scenario examples/ch12/multi_line/scenario.json --db repair_lab_walkthrough.sqlite3 read --actor operator_a --alarm A-111
python -X utf8 -m repair_system --scenario examples/ch12/multi_line/scenario.json --db repair_lab_walkthrough.sqlite3 propose --actor operator_a --alarm A-111
python -X utf8 -m repair_system --scenario examples/ch12/multi_line/scenario.json --db repair_lab_walkthrough.sqlite3 submit R-001 --actor executor_a
python -X utf8 -m repair_system --scenario examples/ch12/multi_line/scenario.json --db repair_lab_walkthrough.sqlite3 approve R-001 --actor supervisor_a
python -X utf8 -m repair_system --scenario examples/ch12/multi_line/scenario.json --db repair_lab_walkthrough.sqlite3 submit R-001 --actor executor_a --simulate-timeout
python -X utf8 -m repair_system --scenario examples/ch12/multi_line/scenario.json --db repair_lab_walkthrough.sqlite3 receipt R-001 --actor operator_a
python -X utf8 -m repair_system --scenario examples/ch12/multi_line/scenario.json --db repair_lab_walkthrough.sqlite3 submit R-001 --actor executor_a
python -X utf8 -m repair_system --scenario examples/ch12/multi_line/scenario.json --db repair_lab_walkthrough.sqlite3 history R-001 --actor auditor_a
python -X utf8 -m repair_system --scenario examples/ch12/multi_line/scenario.json --db repair_lab_walkthrough.sqlite3 metrics --actor auditor_plant
```

按顺序逐条执行。第 4 条应返回退出码 1 和“申请尚未审批”。第 6 条应返回退出码 2 和“响应超时 / 待反查”。第 7 和第 8 条应各返回同一份回执。

```json
{
  "request_id": "R-001",
  "work_order_id": "W-001",
  "status": "待派工",
  "result": "已创建"
}
```

在操作记录中找到一次 `order_created`。审计指标中 `requests`、`approved`、`created` 都应为 1。此时交班人可以按 `W-001` 跟进派工，后续领取、维修及验收各自需要凭据。
