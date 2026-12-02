# 《让AI管理业务》随书示例

在 GitHub 打开仓库的 `main` 分支，选择 **Code → Download ZIP**。解压后，进入包含 `repair_system/` 和 `examples/` 的目录。[GitHub 仓库 main 分支](https://github.com/congde/ai-ontology-examples/tree/main)

从第 1 章跑通维修工单，再按章查找数据、程序和预期结果。[按章找示例](examples/README.md)

## 先跑通维修工单

在仓库根目录打开终端，使用 Python 3.11 或更新版本。为本次演练选一个尚不存在的数据库文件名，例如 `demo.sqlite3`。离线演练只用 Python 标准库。

```text
python -X utf8 -m repair_system --db demo.sqlite3 demo
```

运行结束后，按申请 R-001 查到工单 W-001，状态为“待派工”。要逐条对照书里的起草、审批、提交和反查，可继续读[系统操作指南](repair_system/README.md)。

| 目录 | 内容 |
| --- | --- |
| `repair_system/` | 第 1、10–14 章共用的维修工单系统、告警样本和操作指南 |
| `examples/` | 按章号排列的练习，附运行位置、命令和预期结果 |
| `tests/` | 工具权限、审批、超时反查和防重复等回归用例 |

示例使用教学数据，软件采用 [MIT 许可证](LICENSE)。
