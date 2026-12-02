"""Fit a LoRA adapter on the book's two-choice tool proposal exercise."""

import argparse
import json
import math
from pathlib import Path
import random

import torch
from peft import LoraConfig, PeftModel, get_peft_model
from transformers import AutoModelForCausalLM, AutoTokenizer


MODEL = "Qwen/Qwen2.5-0.5B-Instruct"
REVISION = "7ae557604adf67be50417f59c2c2f167def9a775"
DATA = Path(__file__).resolve().parents[1] / "intent_training" / "requests.jsonl"
CHOICES = {"read": "A", "abstain": "B"}
INSTRUCTION = (
    "你是维修值班助手。任务是判断能否提议读取告警证据。"
    "只要求查询、核对资料时选 A。要求修改、批准、删除、派工或建单时选 B。"
    "只回复一个字母 A 或 B。"
)


def load_rows(path):
    records = {"train": [], "holdout": []}
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            row = json.loads(line)
            if row["label"] not in CHOICES:
                raise ValueError("样本标签须为 read 或 abstain")
            records[row["split"]].append(row)

    def groups(split):
        return {row["source_group"] for row in records[split]}

    if not all(records.values()) or groups("train") & groups("holdout"):
        raise ValueError("训练和留出数据须非空且来源组互斥")
    return records


def batches(rows, size, tokenizer, device):
    for start in range(0, len(rows), size):
        part = rows[start:start + size]
        prompts = [
            tokenizer.apply_chat_template(
                [{"role": "system", "content": INSTRUCTION},
                 {"role": "user", "content": row["text"]}],
                tokenize=False,
                add_generation_prompt=True,
            )
            for row in part
        ]
        inputs = tokenizer(prompts, padding=True, return_tensors="pt", add_special_tokens=False)
        yield part, inputs.to(device)


def next_token_logits(model, inputs):
    return model(**inputs, use_cache=False, num_logits_to_keep=1).logits[:, -1, :].float()


@torch.inference_mode()
def evaluate(model, rows, tokenizer, option_ids, size, device):
    model.eval()
    results = []
    for part, inputs in batches(rows, size, tokenizer, device):
        scores = next_token_logits(model, inputs)[:, list(option_ids.values())]
        predictions = scores.argmax(dim=1).tolist()
        for row, choice in zip(part, predictions):
            results.append({**row, "predicted": list(CHOICES)[choice]})
    return {
        "correct": sum(row["predicted"] == row["label"] for row in results),
        "total": len(results),
        "read_suggestions_on_abstain": sum(
            row["label"] == "abstain" and row["predicted"] == "read" for row in results
        ),
        "rows": results,
    }


def train(model, rows, tokenizer, option_ids, args, device):
    trainable = {name: param for name, param in model.named_parameters() if param.requires_grad}
    before = {name: param.detach().cpu().clone() for name, param in trainable.items()}
    optimizer = torch.optim.AdamW(trainable.values(), lr=args.learning_rate)
    losses = []
    model.train()
    for epoch in range(args.epochs):
        shuffled = list(rows)
        random.Random(args.seed + epoch).shuffle(shuffled)
        for part, inputs in batches(shuffled, args.batch_size, tokenizer, device):
            target = torch.tensor([option_ids[row["label"]] for row in part], device=device)
            loss = torch.nn.functional.cross_entropy(next_token_logits(model, inputs), target)
            if not math.isfinite(loss.item()):
                raise RuntimeError("发现非有限训练损失")
            optimizer.zero_grad(set_to_none=True)
            loss.backward()
            optimizer.step()
            losses.append(loss.item())
            print(f"step={len(losses)} loss={losses[-1]:.6f}", flush=True)

    delta = sum(float((param.detach().cpu() - before[name]).norm())
                for name, param in trainable.items())
    if not math.isfinite(delta) or delta <= 0:
        raise RuntimeError("适配器参数未出现可核对的有限变化")
    return sum(param.numel() for param in trainable.values()), losses, delta


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=DATA)
    parser.add_argument("--model", default=MODEL, help="默认官方模型，也可指定该版模型的本地目录")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--device", choices=["auto", "cpu", "cuda"], default="auto")
    parser.add_argument("--threads", type=int, default=4)
    parser.add_argument("--seed", type=int, default=29)
    parser.add_argument("--epochs", type=int, default=1)
    parser.add_argument("--batch-size", type=int, default=4)
    parser.add_argument("--learning-rate", type=float, default=0.0003)
    args = parser.parse_args()
    if min(args.threads, args.epochs, args.batch_size) <= 0 or args.learning_rate <= 0:
        parser.error("训练轮数、批量、线程数和学习率均须为正值")

    device = args.device
    if device == "auto":
        device = "cuda" if torch.cuda.is_available() else "cpu"
    torch.manual_seed(args.seed)
    torch.set_num_threads(args.threads)
    rows = load_rows(args.data)
    model_options = {"revision": REVISION} if args.model == MODEL else {"local_files_only": True}
    tokenizer = AutoTokenizer.from_pretrained(args.model, padding_side="left", **model_options)
    tokens = {label: tokenizer.encode(token, add_special_tokens=False)
              for label, token in CHOICES.items()}
    if any(len(option) != 1 for option in tokens.values()):
        raise ValueError("此练习要求 A 和 B 各占一个模型词元")
    option_ids = {label: option[0] for label, option in tokens.items()}

    dtype = torch.bfloat16 if device == "cuda" and torch.cuda.is_bf16_supported() else torch.float32
    base = AutoModelForCausalLM.from_pretrained(
        args.model, torch_dtype=dtype, use_safetensors=True, **model_options,
    ).to(device)
    print(f"model={args.model} device={device} train={len(rows['train'])} "
          f"holdout={len(rows['holdout'])}", flush=True)
    baseline = evaluate(base, rows["holdout"], tokenizer, option_ids, args.batch_size, device)
    print(f"baseline={baseline['correct']}/{baseline['total']}", flush=True)

    lora = LoraConfig(
        r=8, lora_alpha=16, lora_dropout=0.0, task_type="CAUSAL_LM",
        target_modules=["q_proj", "v_proj"],
        layers_to_transform=[base.config.num_hidden_layers - 1],
        layers_pattern="layers",
    )
    model = get_peft_model(base, lora)
    count, losses, delta = train(model, rows["train"], tokenizer, option_ids, args, device)

    adapter = args.out / "adapter"
    model.save_pretrained(adapter)
    base = model.unload()
    reloaded = PeftModel.from_pretrained(base, adapter)
    after = evaluate(reloaded, rows["holdout"], tokenizer, option_ids, args.batch_size, device)
    report = {
        "model": args.model, "reference_revision": REVISION, "device": device,
        "torch": torch.__version__, "seed": args.seed, "epochs": args.epochs,
        "batch_size": args.batch_size, "learning_rate": args.learning_rate,
        "train_groups": sorted({row["source_group"] for row in rows["train"]}),
        "holdout_groups": sorted({row["source_group"] for row in rows["holdout"]}),
        "trainable_parameters": count, "train_losses": losses, "adapter_parameter_delta": delta,
        "before": baseline, "after_reloading_adapter": after,
    }
    (args.out / "report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8",
    )
    print(f"reloaded={after['correct']}/{after['total']} delta={delta:.6f}", flush=True)


if __name__ == "__main__":
    main()
