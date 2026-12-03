# 用 LoRA 训练告警工具提议

这项练习给 Qwen2.5-0.5B-Instruct 的最后一层注意力训练 LoRA 适配器。模型读一条交班请求，在两个答案里选一个。A 表示可以提议只读取证，B 表示暂不提议。训练和留出数据来自[同章的合成交班请求](../intent_training/requests.jsonl)，两组按来源分开。

模型选择属于业务流程的第一步建议。实际取证仍由主系统核对工具、告警编号、操作权限与设备范围。审批和写入分别由对应岗位操作。练习只在本地计算答案和更新适配器权重。

在独立 Python 环境中，从仓库根目录执行以下命令。本页复测使用 Windows x64、Python 3.8.6 和 PyTorch 2.3.0 CPU 版。若使用其他 Python 版本，先核对该平台的依赖安装包。PyTorch 2.3.0 提供 Windows x64 的 Python 3.11 和 3.12 安装包。首次运行需下载固定版本的官方模型，权重约 1 GB。

```powershell
python -m pip install -r examples/ch13/lora/requirements.txt
python -X utf8 -m examples.ch13.lora.train_lora --out lora_run
```

已下载该版本的模型和分词器时，使用 `--model 本地模型目录` 离线运行。`--out` 指向训练结果目录。复查本页记录时，在命令末尾加 `--device cpu --threads 8`。固定版本与脚本常量一致。

训练逐批打印损失。程序只对正确选项的下一个词元计算交叉熵，然后执行反向传播。训练后比较适配器参数的变化，保存权重，再从磁盘重新载入，在同一组留出样本上比较基础模型与加载适配器后的模型。两次评测均比较 A、B 两个候选词元的得分。

- `adapter/` 保存适配器参数和配置，加载仍需同版基础模型。
- `report.json` 保存训练参数、各步损失、适配器参数变化量、两轮逐条预测与计数。
- `read_suggestions_on_abstain` 计数表示模型在哪些应暂停的样例上提出了读取建议。工具校验的通过与拒绝由主系统的独立回归测试核对。

[随书运行记录](recorded-run.json)使用 Windows 上的 PyTorch 2.3.0 CPU 版和 8 个运算线程。训练用 16 条样本，1 轮共 4 次参数更新。22,528 个可训练参数所在张量的变化范数之和为 0.200268。基础模型在 8 条留出样本上答对 7 条，载入训练后的适配器答对 6 条。两个版本都错把 A-207 的改写请求当成取证建议，训练版又把 A-201 的只读核查归为暂停。按这组对照，保留基础模型作为演练的比较基线。

这组小样本用于复查训练、保存、载入与评测。部署前评估需要另备符合使用范围和来源分布的真实任务样本。

[Qwen 官方模型与固定提交](https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct/tree/7ae557604adf67be50417f59c2c2f167def9a775) · [LoRA 原论文](https://arxiv.org/abs/2106.09685) · [PEFT LoRA 0.13.2 文档](https://huggingface.co/docs/peft/v0.13.2/en/package_reference/lora)
