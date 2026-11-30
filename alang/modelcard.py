"""Model Card 规范 —— 开源微调模型的「说明书」。

用户构想：推出基于 A-Lang 的微调模型时，**公开参数、说明基座模型、数据与许可证**。
本模块把 Model Card 结构化，产出可复现、可审计的模型说明（对齐 Hugging Face Model Card 惯例），
作为 A-Lang 产品线的「开源微调模型」交付规范。

    from alang import model_card
    mc = model_card(
        name="alang-intent-zh-0.1",
        base_model="Qwen/Qwen2.5-1.5B-Instruct",
        params="1.5B (LoRA, rank=16)",
        task="意图识别（评测指令 → action/targets/params）",
        license="Apache-2.0（基座）",
        method="LoRA",
        data=["A-Lang 评测指令语料（含 7 类动作标注）"],
        eval_metrics={"intent_acc": 0.93, "f1": 0.91},
    )
    mc.to_markdown()
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class ModelCard:
    name: str
    base_model: str                 # 基座模型（说明在什么基础上微调）
    params: str                     # 参数量 / 适配器规模
    task: str                       # 任务定位
    license: str                    # 许可证（区分基座与微调部分）
    method: str = "LoRA"            # 微调方法（LoRA / 全参 / SFT / DPO…）
    data: list[str] = field(default_factory=list)        # 数据来源 / 规模
    eval_metrics: dict[str, Any] = field(default_factory=dict)
    description: str = ""
    how_to_use: str = ""
    version: str = "0.1.0"

    def to_markdown(self) -> str:
        L = ["# Model Card: %s" % self.name, "",
             "| 项 | 内容 |", "|---|---|",
             "| 模型名 | %s |" % self.name,
             "| 版本 | %s |" % self.version,
             "| 基座模型 | %s |" % self.base_model,
             "| 参数量 / 适配器 | %s |" % self.params,
             "| 任务 | %s |" % self.task,
             "| 微调方法 | %s |" % self.method,
             "| 许可证 | %s |" % self.license]
        if self.description:
            L.append("| 简介 | %s |" % self.description)
        L.append("")
        L.append("## 训练数据")
        for d in self.data:
            L.append("- %s" % d)
        if self.eval_metrics:
            L.append("")
            L.append("## 评测结果")
            L.append("| 指标 | 值 |")
            L.append("|---|---|")
            for k, v in self.eval_metrics.items():
                L.append("| %s | %s |" % (k, v))
        if self.how_to_use:
            L.append("")
            L.append("## 用法")
            L.append(self.how_to_use)
        return "\n".join(L)

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name, "version": self.version, "base_model": self.base_model,
            "params": self.params, "task": self.task, "license": self.license,
            "method": self.method, "data": self.data,
            "eval_metrics": self.eval_metrics, "description": self.description,
        }

    def report(self) -> "ModelCard":
        print(self.to_markdown())
        return self


def model_card(name: str, base_model: str, params: str, task: str, license: str,
               **kw: Any) -> ModelCard:
    """构造 ModelCard。必填：name / base_model / params / task / license。"""
    return ModelCard(name=name, base_model=base_model, params=params,
                     task=task, license=license, **kw)
