"""AEAction 子包：action 维度能力 mixin 与 born_action 信息包装。

含根因生成目标（AETargetCapability）、action catalog（AEActionCatalog）、
角色信息（AEActionClarify）、目标优化（AEActionOptimize）、完成汇总（AEActionComplete）
等 mixin；AEActionBase 为各 action 的基类（统一以 AEFlowInfo 为 flow 基座，含 born_action 信息包装 AEActionInfo）。
AETargetCapability/AEActionCatalog 由 AERole 继承；其余作为 action handler 被 AEOrchestrator 调用。
"""
