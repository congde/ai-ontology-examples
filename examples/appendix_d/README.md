# 本地图查询与来源核对

先按第 9.3.1 节核实订单归属，再按第 9.3.2 节图 9-4 核对交班决定和两条来源。订单与工单是两组独立样本。练习只用本地教学数据，不办理实际业务。

## 准备练习副本

复制本目录到一个可写位置，在终端进入复制后的目录。用 Python 3.12 安装 Semantica 0.7.0 和 Oxigraph 本地图存储组件。首次安装需要访问软件包源，安装后脚本使用本地教学数据，无需模型账号。

输入为 [orders.csv](orders.csv)。按下列顺序运行三个脚本。安装时使用 Python 3.12，书中 Windows 复测用的 pyoxigraph 版本为 0.5.0。

1. `demo_d2.py` 把订单、`belongsTo` 和客户组成三元组，用 SPARQL 查 O-001。预期客户 C-001 取自已核实的教学原单。
2. `demo_d3.py` 为 T-001 生成一次交班决定，记录工单与设备台账的摘录。请记下终端输出的决定编号。
3. `demo_d4.py` 从同一目录读取刚生成的决定文件，导出两条来源。

首次启动时，加载依赖可能需要一段时间。请等 `demo_d3.py` 打印“已记录教学决定”和编号并返回命令提示符，再运行 `demo_d4.py`。如果程序报错，请先核对环境和本轮输出，避免把上一次留下的文件当成本轮结果。

## Windows PowerShell

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe --version
.\.venv\Scripts\python.exe -m pip install 'semantica[tripletstore-oxigraph]==0.7.0' 'pyoxigraph==0.5.0'
.\.venv\Scripts\python.exe demo_d2.py
.\.venv\Scripts\python.exe demo_d3.py
.\.venv\Scripts\python.exe demo_d4.py
```

如果没有 `py` 启动器，先用 `python --version` 核对解释器为 3.12，再用 `python -m venv .venv` 创建环境。也可以用已安装的 Python 3.12 可执行文件的完整路径运行 `-m venv .venv`。确认版本与依赖安装成功后再运行脚本。

## macOS 或 Linux Bash

```bash
python3.12 -m venv .venv
.venv/bin/python --version
.venv/bin/python -m pip install 'semantica[tripletstore-oxigraph]==0.7.0' 'pyoxigraph==0.5.0'
.venv/bin/python demo_d2.py
.venv/bin/python demo_d3.py
.venv/bin/python demo_d4.py
```

## 核对输出

| 脚本 | 核对的结果 |
| --- | --- |
| [demo_d2.py](demo_d2.py) | 输出 JSON。`customers` 只有 `https://example.org/enterprise/C-001`，`file` 为 `orders.csv`，`source_rows` 有 O-001 的一行，含 C-001、教学订单清单O-001行和 `v1.1`。 |
| [demo_d3.py](demo_d3.py) | 显示“已记录教学决定”和本轮生成的编号，写出 `ticket-context.json`。文件内编号与终端相同，来源版本为“教学样本v1.1”，结论为“留在未完成清单并请有权人复核”。 |
| [demo_d4.py](demo_d4.py) | 显示 `ticket-source.json` 和同一决定编号。两份 JSON 的 `decision_id` 与 `source_version` 分别相同，导出项的来源位置为“T-001 行”和“E-001 行”，各有 `checksum`。 |

检查错绑反例时，先备份练习目录中的 `orders.csv`，将唯一记录的 C-001 改为 C-002，再运行 `demo_d2.py`。预期报出含有 C-002 的 `AssertionError`，程序在生成 JSON 前停止。恢复原文件后再运行一次，核对重新返回 C-001。实际业务归属应回到原订单审核。

## 按图 9-4 复查一次交班

把两份文件中的 `decision_id` 与本轮终端打印的编号逐一核对。再打开本轮运行的 `demo_d3.py`，将结论 `outcome`、版本 `source_version` 与脚本输入核对。脚本中的置信度和位置标签均为教学设定。每份文件都应有两条来源，按 `entity_id` 找到 T-001 和 E-001，各出现一次。

| 核对项 | 决定文件 ticket-context.json | 来源文件 ticket-source.json |
| --- | --- | --- |
| 文档 | `document` | `source_document` |
| 行位 | `location` | `source_location` |
| 摘录 | `quote` | `source_quote` |

核对无误后，将两份 JSON 和本轮的 `demo_d3.py` 一起复制到以决定编号命名的归档目录。以下两项各用一份独立的练习副本，保留原归档。

### 版本相同，决定编号不同

只重跑 `demo_d3.py`。决定文件已有新编号，来源文件还属于上一次交班。即使版本和工单号相同，也不能合在一起使用。再跑 `demo_d4.py`，两边编号应重新一致。

### 两份摘录一致，却都抄错了

只把决定文件中 T-001 的 `quote` 里的“处理中”改为“已完成”，保存为 UTF-8 后重跑 `demo_d4.py`。两份文件现在都写着“已完成”。回到脚本里的 `sources`，再对照第 9.2.1 节的甲/T-001 和乙/E-001。工单仍在处理，设备的运行记录不能证明工单已经办完。

本例的 `checksum` 计算包含导出记录的时间，没有覆盖行位和摘录。同一来源再次导出，校验值也可能不同。核对业务事实时还须按位置打开当时的原件。练习结束后依次重跑后两个脚本，恢复正确摘录并核对编号。

## 从练习回到业务

| 任务 | 本练习能核查的内容 | 实际使用还要核实 |
| --- | --- | --- |
| 订单归属 | 查询端点和同批输入中的原行 | 原订单、受检范围、缺失或类型错误的关系 |
| 工单交班 | 决定编号、交班结论和两条来源 | 本单处理结论、设备记录、交班权限和接班签收 |
| 历史更正 | 来源位置和采用版本 | 当时可见的版本、变更依据及受影响的决定 |
| 办理与复盘 | 判断及其依据 | 表 12-5 中的审批、提交、业务回执及后续处理 |

## 可选扩展：把获准材料交给检索

本地练习到来源导出为止。若另行接入 Semantica 0.7.0 的 `AgentContext`，需提供 `vector_store`。同时传入 `knowledge_graph` 时，在接入环境安装 `graph-embeddings` 依赖并验证二者能否共同初始化。版本说明见 [PyPI 发布页](https://pypi.org/project/semantica/0.7.0/) 和 [项目问题 #1723](https://github.com/semantica-agi/semantica/issues/1723)。

按第 11.5 节复验不同账号的对象、字段和时间范围。若用户只获准读取 T-001 的状态，就只能送入该状态，不能一并送入 E-001 台账摘录。若涉及办理，事前查审批，事后查回执。

[返回第 9 章练习](../ch09/README.md) · [返回书中配套示例入口](../README.md)
