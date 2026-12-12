# 第 14 章 双产线验收

第 14.2 节用同一份独立练习库比较两条产线。章首第 70 天尚未查回工单的申请属于另一项试点，须另行对账。

使用 Python 3.11 或更新版本，从仓库根目录打开 PowerShell。若本机使用 `py -3`，请统一替换下面的 `python`。首次运行使用新库，重做时只改共用参数中的库名。两段在同一窗口逐行运行。

## 甲线正常建单

```powershell
$lineArgs = @('-X','utf8','-m','repair_system',
             '--scenario','examples/ch12/multi_line/scenario.json',
             '--db','ch14-lines.db')
python @lineArgs propose --actor operator_a --alarm A-111
python @lineArgs approve R-001 --actor supervisor_a
python @lineArgs submit R-001 --actor executor_a
python @lineArgs receipt R-001 --actor operator_a
python @lineArgs history R-001 --actor auditor_plant
```

保留 R-001 对应 W-001 的回执，确认历史里只有一次 `order_created`。

## 乙线建单后响应丢失

```powershell
python @lineArgs propose --actor operator_b --alarm A-211
python @lineArgs approve R-002 --actor supervisor_b
python @lineArgs submit R-002 --actor executor_b --simulate-timeout
$LASTEXITCODE
python @lineArgs receipt R-002 --actor operator_b
python @lineArgs submit R-002 --actor executor_b
python @lineArgs history R-002 --actor auditor_plant
```

第三条预期显示“响应超时”，退出码为 2。确认后再逐行反查、重试和查历史。两次返回的申请号应为 R-002，工单号应为 W-002。保存两份终端回执，核实历史中只出现一次 `order_created`。这里的重试只用于验证教学沙箱的去重行为。

## 第 14.2.1 节 · 单独复跑超时反查

```powershell
python -X utf8 -m unittest discover -s tests -k submission_timeout
```

应实际执行一项测试并通过。核对[测试用例](../../tests/test_repair_system.py)中的审批前拒绝、超时反查和重试结果。该测试自建数据，不使用上面的双产线库。现场试用另需拟发岗位的授权、目标系统按原申请号返回的结果和停写后的反查记录。

[返回随书指南目录](../README.md)
