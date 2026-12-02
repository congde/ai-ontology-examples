# 第 11 章 工单交班与终端交付

- [工单查询与交班](ticket_handover/README.md)按四单和两种五单材料生成交班结果，对照第 11.2、11.3 和 11.6 节。
- [终端交付核查](delivery/README.md)用相同的方法检查到货待验与未到货，接续第 11.6.4 节。

第 11.5.1 节的工具和告警范围复测，在仓库根目录运行。

```text
python -X utf8 -m unittest discover -s tests -k scoped_read
```

终端应显示 `Ran 1 test` 和 `OK`。测试确认更换工具、改告警号、额外声明审批的三份提议均被拒绝。
