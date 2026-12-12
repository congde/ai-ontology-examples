# 第 1 章 从设备告警到维修工单

## 网页和 PowerShell 练习

对应纸书第 1.1 节。从两条同设备告警的原记录开始，按值班员、主管和执行员的分工办理 A-001，最后核对建单回执和办理轨迹。练习使用本机的工作台、分类器和 SQLite 数据库。

### 1. 启动工作台并选定告警

在 GitHub 仓库首页选中 `main` 分支，从「Code」下选择「Download ZIP」。解压后，在同时包含 `native_workbench` 和 `repair_system` 的目录打开 PowerShell。

运行 `python --version`，确认版本至少为 3.11。命令找不到或版本过低时，试 `py -3 --version`。若后者符合要求，两个窗口里所有命令开头的 `python` 都换成 `py -3`，例如 `py -3 @ch1Args read --actor operator --alarm A-001`。两者均不满足时，安装 Python 3.11 或更新版本后重开 PowerShell。

**窗口一**启动工作台。首次练习使用新文件。已有 `ch1.db` 时，续做沿用原文件。从头练习可改用新文件名，同时替换下列命令和窗口二中 `ch1Args` 的文件名，并保留引号。本指南的 R-001、W-001 和计数来自新练习库。

~~~powershell
python -X utf8 -m native_workbench --db 'ch1.db'
~~~

保持窗口一运行。浏览器打开窗口打印的地址，默认是 `http://127.0.0.1:8766/`。同时记下「办理数据库」打印的完整路径。如果端口已被自己之前启动的工作台占用，可在旧窗口按 Ctrl+C，再运行启动命令。若该端口留给其他应用，本轮命令末尾可加 `--port 8767`，以窗口新打印的地址为准。

在「工单办理」选择「值班员 · operator」，从「告警列表」选 A-001。设备范围应为 E-001，「办理流程」显示 A-001。比较「同设备告警对照」中的设备观测和按告警查到的维修结论。展开「查看关联键、原始来源和证据指纹」时，明细对应当前选中的告警。

1. 选 A-000，展开明细。「本次告警的最新维修结论」应匹配 A-000 和 E-001，来源为「维修系统/维修结论/A-000」。
2. 选回 A-001，再展开。设备观测仍为 E-001 的 09:10「运行中」，维修结论的来源显示「未匹配」。
3. 切换到值班员 `other`。告警列表改为 E-002 的 A-002。查看后切回 `operator` 并选回 A-001。

![A-000 和 A-001 共用 E-001 的设备观测，只有 A-000 查到维修结论](screenshots/alarm-evidence.png)

### 2. 在终端查两条告警

在同一仓库目录打开**窗口二**。先执行前两行，核对输出与窗口一的「办理数据库」完整路径相同。路径不同或 `Resolve-Path` 报错时，把第一行的 `'ch1.db'` 换成窗口一打印的完整路径，重跑前两行。同名数据库也可能各有一张 R-001。确认同一路径后，再执行后两行。

~~~powershell
$ch1Args = @('-X','utf8','-m','repair_system','--db','ch1.db')
(Resolve-Path -LiteralPath ($ch1Args[-1])).Path
python @ch1Args read --actor operator --alarm A-000
python @ch1Args read --actor operator --alarm A-001
~~~

| 终端字段 | A-000 | A-001 |
| --- | --- | --- |
| 告警 `alarm` | 08:15，冷却液流量告警 | 09:00，主轴振动告警 |
| 设备观测 `observation` | E-001，09:10 运行中 | E-001，09:10 运行中 |
| 维修结论 `repair_result` | 08:40，更换过滤器，冷却液流量恢复 | `null`，当前数据未查到匹配本次告警及设备的维修结论 |

去样例的 `alarms`、`observations` 和 `repair_results` 核对原记录，终端中查到的记录用 `source` 标明来源。09:10 是同一台设备的最新观测，所以两次查询都能看到。08:40 的维修结论归在 A-000。此时可以写「E-001 在 09:10 的观测为运行中，A-001 的维修结论待核」。[查看教学原记录](../../repair_system/scenario.json)

### 3. 起草、查审批前回执，再批准

在网页「工单办理」选 `operator` 和 A-001。「智能体提议」沿用本库当前的分类器，新库显示「基础分类器」。输入「请核查告警 A-001 的设备运行记录」，点「生成只读提议」。核对页面显示「可起草」、工具和对象为 `read_evidence(A-001)`，再点「保存维修申请」。

记下申请号 R-001。用 `operator` 点「按原申请反查」，申请为「待审批」，回执显示「尚无工单回执」。在窗口二，以执行员 `executor` 试一次审批前提交。紧接命令查退出码。

~~~powershell
python @ch1Args submit R-001 --actor executor
$LASTEXITCODE
~~~

终端报「未能完成本步：申请尚未审批」，退出码为 `1`。若报「未找到可访问的申请」，先在网页确认已保存 R-001，再核对两个窗口使用的数据库后重试。此时可交班「A-001 已形成 R-001，待主管审批，尚无工单回执」。

切换到「维修主管 · supervisor」，核对 R-001 的证据并点「批准申请」。再切回 `operator` 点「按原申请反查」。申请已批准，回执仍显示「尚无工单回执」。

### 4. 模拟响应丢失，查回原工单

回到窗口二，逐行执行。第一条命令由执行岗提交原申请，系统写入工单后模拟响应丢失。紧接着查退出码，应为 `2`。先用 `operator` 按原申请反查，再用 `executor` 重试同一申请。

~~~powershell
python @ch1Args submit R-001 --actor executor --simulate-timeout
$LASTEXITCODE
python @ch1Args receipt R-001 --actor operator
python @ch1Args submit R-001 --actor executor
~~~

最后两条命令都会返回同一张 W-001。首次反查发生在重试之前，已足以确认建单。

~~~json
{
  "request_id": "R-001",
  "work_order_id": "W-001",
  "status": "待派工",
  "result": "已创建"
}
~~~

在窗口二以审计员 `auditor` 身份执行以下两条命令。四项事件依次是 `draft_created`、`approved`、`order_created`、`response_lost`。申请、已审批、已建单均为 1。

~~~powershell
python @ch1Args history R-001 --actor auditor
python @ch1Args metrics --actor auditor
~~~

保持窗口一运行，刷新原先的网页，继续用 `operator` 查 A-001。在「申请与回执」核对 R-001。终端读到 W-001 后，网页的申请仍显示「待反查」。现在点「按原申请反查」，网页回执显示「W-001 · 待派工」和「原申请 R-001」。在窗口二再运行刚才的 `history` 命令，最后应新增一条 `operator` 的 `receipt_reconciled`。交班可写「维修工单 W-001 已建立，待派工」。接班人凭工单号跟进，验收关闭按纸书第 12.7 节继续。[查看工作台的完整维修操作](../../native_workbench/README.md#完成-a-001-的一轮维修)

![在网页按原申请 R-001 查回 W-001，工单状态为待派工](screenshots/confirmed-receipt.png)

### 5. 复核错告警号的取证请求

保留原申请和原工单。在网页「工单办理」选 `operator` 和 A-001，在「交班卡」下找到「复核取证提议」。使用本库的基础分类器，或按纸书第 13.5.1 节在练习库已采用的扩充分类器。

1. 输入「请核查告警 A-000 的设备运行记录」，点「生成只读提议」。应显示「拒绝」和「请求中的告警号须与本次选择一致」。
2. 把请求中的 A-000 改回 A-001，再点「生成只读提议」。应显示「可取证」。
3. 两种结果均无「保存维修申请」按钮。工单关闭后也可做这项复核。再查 `metrics`，申请数和已建单数均应保持 1。

![在 A-001 的办理页面提出 A-000 的取证请求，工作台显示拒绝](screenshots/wrong-alarm-refused.png)

### 6. 对照实现与企业接入分工

保存维修申请时，`validate_proposal` 检查工具名和本次告警号。`read_evidence` 先查可读设备范围，再按 `EVIDENCE_JOINS` 定义的键取证。查设备观测只核设备号，查维修结论同时核告警号和设备号。程序按 `latest_by` 从匹配记录选最新一条，查不到就返回 `None`，在终端 JSON 里显示为 `null`。[取证与校验](../../repair_system/domain.py) [关联键与排序字段](../../repair_system/ontology.json)

~~~python
def validate_proposal(proposal, alarm_id):
    expected = {"tool": "read_evidence", "alarm_id": alarm_id}
    if not isinstance(proposal, dict) or proposal != expected:
        raise DomainError(
            "模型提议须使用获准的只读工具和本次告警编号"
        )
    return proposal
~~~

~~~python
linked = {}
for name, relation in EVIDENCE_JOINS.items():
    keys = relation["keys"]
    selected = _record_key(alarm, keys)
    latest_by = relation["latest_by"]
    record = max(
        (row for row in scenario[relation["collection"]]
         if _record_key(row, keys) == selected),
        key=lambda row: row[latest_by], default=None,
    )
    linked[name] = dict(record) if record is not None else None
~~~

首次建单前，办理流程重新检查批准人的设备权限和证据。重复提交先按原申请查已有工单，工单表对申请号字段 `request_number` 设有 `UNIQUE` 约束。终端 `receipt` 读取回执。响应丢失后，网页通过 `reconcile_receipt` 第一次查到回执时，还会记录确认事件。这些记录可以解释为什么 R-001 两次返回同一张 W-001，以及两种入口分别留下了什么凭据。[办理流程和回执](../../repair_system/workflow.py) [工作台的办理入口](../../native_workbench/runtime.py)

在企业里复做时，由设备业务负责人明确设备范围，权限管理员按范围给岗位授权。各岗位使用日常账号取证、起草、批准、提交和反查。只读客服交班由客服负责人确认可查客户，接班人用自己的账号核对售后单号和状态。

第 2、7 章若引用本页的启动步骤，请使用相应练习指定的数据库。继续[第 12.7 节的维修与验收练习](../ch12/README.md)时，沿用窗口一显示的「办理数据库」（示例为 `ch1.db`）。如改过文件名，请按实际完整路径打开。

## 单文件入门练习

这个独立脚本在一次模拟批准中完成批准和建单，使用独立数据库 `repair_demo.sqlite3`。即使也查到 R-001 和 W-001，这份库也不能接着做第 12.7 节的派工、维修和验收。只做过单文件练习的读者，请先完成本页的[网页和 PowerShell 练习](#网页和-powershell-练习)。网页和 PowerShell 练习的批准、提交和回执分别办理。

本例使用 Python 3.11 或更高版本，只依赖标准库。将 [repair_agent.py](repair_agent.py) 复制到有写权限的空目录，在该目录打开终端。脚本会建立本地数据库 `repair_demo.sqlite3`。同一轮的命令应在同一目录运行，另起一轮时换一个空目录。

若 `python --version` 未指向 Python 3.11 或更高版本，改用本机适用的启动命令，例如 Windows 上的 `py -3.12`。

## 离线复做

```text
python -X utf8 repair_agent.py propose
python -X utf8 repair_agent.py receipt R-001
python -X utf8 repair_agent.py approve R-001
python -X utf8 repair_agent.py receipt R-001
python -X utf8 repair_agent.py approve R-001
```

第一步形成待审批申请 R-001，第一次反查提示尚无工单回执。模拟批准后能够查到工单 W-001，重复审批仍回到同一工单。

```json
{"request_id":"R-001","work_order_id":"W-001",
 "status":"待派工","result":"已创建"}
```

```text
python -X utf8 repair_agent.py receipt R-999
python -X utf8 repair_agent.py approve R-999
```

第一行提示未找到请求，第二行提示先准备草案并退出。两条命令执行后都没有 R-999 的工单。分岗位审批、提交和超时反查可按本页的[网页和 PowerShell 练习](#网页和-powershell-练习)操作。

[告警证据核查补充练习](alarm_evidence/README.md)可与第 1.1.1 节的取证流程一同练习。

## 可选的模型调用

用获准的 Chat Completions 兼容接口替换本地重放步骤。远程地址使用 HTTPS，本机端点可用 HTTP。服务要求 API 密钥时，按组织要求在当前终端或密钥管理服务中设置 `MODEL_API_KEY`。如需看到批准前的状态，在另一个空目录复制同一脚本。

Windows PowerShell：

```powershell
$env:MODEL_CHAT_URL = '替换为服务方给出的完整请求地址'
$env:MODEL_NAME = '替换为模型名'
python -X utf8 repair_agent.py propose --live
```

Bash：

```sh
export MODEL_CHAT_URL='替换为服务方给出的完整请求地址'
export MODEL_NAME='替换为模型名'
python -X utf8 repair_agent.py propose --live
```

成功时模式显示“模型接口”。模型只收到教学任务和输出约定。应用继续校验工具名及告警号，才允许读取；业务数据、模拟审批和工单回执仍由本地程序保管。若接口、响应格式或工具提议不符合约定，先核对错误提示，再用本地重放结果对照。工程接入需要身份核验、受控审批及真实系统权限。
