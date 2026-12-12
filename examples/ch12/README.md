# 第 12 章 审批、执行与反查

- [派工超时](dispatch/README.md)对应第 12.2 节。用原请求号找回执，再判断可否重试。
- [维修工单系统操作指南](../../repair_system/README.md)对应第 12.3.2 节。从仓库根目录按岗位办 R-001，获批提交超时后反查 W-001。
- [三条产线工单实训](multi_line/README.md)把相同的规则用到三条产线，并核对岗位、范围和记录归属。

## 第 12.3.2 节 · 网页练习

从仓库根目录运行，使用 Python 3.11 或更新版本。若启动命令是 `py -3`，把下面的 `python` 换成 `py -3`。先按 Ctrl+C 停止占用端口的旧工作台。首次练习选用新库名，续做时沿用原库。

```powershell
python -X utf8 -m native_workbench --db "web12.db"
```

1. 打开启动窗口给出的地址，记下「办理数据库」完整路径。值班员在「工单办理」选 A-001，生成只读提议，核对告警号和工具后保存维修申请 R-001。主管核对证据并批准。
2. 执行员点「模拟响应丢失」。此时结果待反查。**如果要做第 13.4.4 节停写演练，请在独立新库做到这里，直接转到[停写反查](../ch13/README.md)，暂不执行第 3 步。**
3. 常规练习中，值班员点「按原申请反查」，核对 W-001 和“待派工”。执行员再点「重试原申请」，应仍返回 W-001。
4. 审计员在「审计与评测」的「申请审计」选择 R-001，点「查看审计记录」。应只有一条「工单已创建」和一条「确认回执」。另两种反查结果按书中表 12-3 推演。

## 命令行对照

这组练习独立建库，按顺序逐条运行。若要更换库名，七行一起改。第二条预期拒绝，第四条预期超时，每次都先查看 `$LASTEXITCODE`，确认分别是 1 和 2 后继续。

```powershell
python -X utf8 -m repair_system --db "r12.db" propose --actor operator --alarm A-001
python -X utf8 -m repair_system --db "r12.db" submit R-001 --actor executor
python -X utf8 -m repair_system --db "r12.db" approve R-001 --actor supervisor
python -X utf8 -m repair_system --db "r12.db" submit R-001 --actor executor --simulate-timeout
python -X utf8 -m repair_system --db "r12.db" receipt R-001 --actor operator
python -X utf8 -m repair_system --db "r12.db" submit R-001 --actor executor
python -X utf8 -m repair_system --db "r12.db" history R-001 --actor auditor
```

第五、六条应返回同一张 W-001。最后一条历史中依次能查到草稿、批准、建单和响应丢失，`order_created` 只有一次。命令行 `receipt` 只读取回执，请另存第五条的输出。网页在响应丢失后首次成功反查会另记「确认回执」。

## 第 12.7 节 · 维修与验收

1. 沿用建单库。若用上面的终端练习，请把网页启动命令里的 `web12.db` 换为 `r12.db`。从第 1 章续做时用原来的库名。若显示「业务写入已暂停」，按 Ctrl+C 停止本地练习服务，保留库路径、去掉 `--read-only` 后重启，刷新网页。
2. 值班员选 A-001，按原申请查回 W-001。若已完成验收，直接核对交班卡。要从头练习，请另用新库。
3. 在「维修与验收」中，维修主管选择 `technician` 并点「确认派工」。切到该维修人员，点「接单开始维修」，填写「维修记录与复测结果」并点「提交维修记录」。
4. 维修主管核对「关单材料核验」中的 `W-001/repair/1`，填写「验收意见」。选择「验收通过并关闭」可复做图 12-7。若选「退回返修」，由原受派人按意见补填复测结果并提交，主管核对 `W-001/repair/2` 后再验收。
5. 展开交班卡「查看交班全文」，确认维修轮次、主管和验收意见相符。保留这份库，可继续做[第 16 章交班复核](../ch16/README.md)。

[返回随书指南目录](../README.md)
