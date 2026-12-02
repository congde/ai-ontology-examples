# 第 5 章 工单查询与关单材料核验

第 5.3 节沿工单查设备和处理状态，第 5.6 节核对处理结论能否作为本单的关单凭据。两个练习沿用 T-001、T-003 和 E-001。

在独立 Python 环境里，从仓库根目录安装依赖。

```text
python -m pip install -r examples/ch09/requirements.txt
```

| 对照正文 | 进入目录 | 在该目录运行 | 预期结果 |
| --- | --- | --- | --- |
| 第 5.3 节 | [ticket_query](ticket_query/) | `python -X utf8 query_rdf_tickets.py` | 列出 T-001 和 T-003 |
| 第 5.6 节 | [closure_check](closure_check/) | `python -X utf8 check_request.py` | 结构通过，可比较配对 1 组，明确错配 1 行 |

候选申请想关闭 T-001，引用的结论归属 T-003。可从[关单测试数据](closure_check/data.ttl)找到两笔归属，再与脚本返回对照。
