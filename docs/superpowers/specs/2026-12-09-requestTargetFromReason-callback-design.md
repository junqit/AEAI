# requestTargetFromReason 回调化 + 下放到各 Action 设计

## Intent & Why

`requestTargetFromReason` 原本在 `on_flow_start` 里对**所有** born_action 子 flow 前置统一生成 goal——对 `optimize_goal` 多余（它自己生成 goal）、对 `clarify_role` 无意义（读 content）。改为：`on_flow_start` 直接 `_execute_born_action()` 分发，`requestTargetFromReason(callback)` 下放到**真正需要 goal 的 action 内部**按需调用，回调驱动 continuation 并回报成功/失败。失败（goal 空）时不带空目标往下走，直接 error 终止。

## Goals

- `requestTargetFromReason(callback)` 接受 `Callable[[bool], None]` 回调，对齐 `request_action_catalog` 签名；`receiveTargetFromReason` 存 goal 后以 `bool(goal)` 判定成功，调 `callback(success)`，不再自己调 `_execute_born_action()`。
- `on_flow_start` born_action 分支直接 `self._execute_born_action()`（不再前置 `requestTargetFromReason()`）。
- 4 个会被派成 born_action 子 flow 且依赖 goal 的 action（`gather` / `execute` / `decompose` / `verify`）各自在 `do_X` 入口调 `self.requestTargetFromReason(self._X_with_target)`；回调 `_X_with_target(success)`：成功跑原方法体、失败 `flow_complete("目标生成失败", error)`。
- `clarify`（读 content）、`optimize`（自生成 goal）、`complete`/`answer`（父 flow 上执行、goal 已存在）不接线。
- 收拢：删 `AERoleOptimize` 重复的 `requestTargetFromReason`/`receiveTargetFromReason` + `AERoleOptimizeFunction.receiveTargetFromReason` 常量，`AERoleBase` 为正本。

## Non-goals

- 不改各 action 的 LLM prompt 文案。
- 不对空 goal 自动重试（失败即 `flow_complete` error 终止）。
- 不改 `_execute_born_action` 的分发逻辑、不改 complete/answer。

## Constraints

- 回调签名 `Optional[Callable[[bool], None]] = None`，与 `request_action_catalog` 一致。
- 成功判据 = goal 非空（`bool(self.input.get_goal())`），与 `receiveOptimizeInput` 一致。
- 路由按 `AE_funcationkey` 字符串经 `self.excutor.exec` 分发；删 Optimize 覆盖后同名字符串经 MRO 落到 `AERoleBase`，不变。
- born_action 子 flow 由 `_create_subflow("")` 创建、content 为空，故 `get_target() = goal or content` 中 goal 是唯一来源——4 个 action 入口 goal 必为空，`requestTargetFromReason` 总会被触发。

## Approaches

- **采纳（各 action 内部调用）**：on_flow_start 直调 `_execute_born_action`；4 个 action 各自在入口 `requestTargetFromReason(回调)`，回调驱动正事 + 失败 error。optimize/clarify 不调，解决 optimize 冗余。代价：改 4 个 action 文件、每个拆成「请求 goal + 回调做正事」两段。
- **否决 A（挪进 _execute_born_action 统一生成）**：dispatch 前统一生成 goal。仍会对 optimize 多余生成一次，没解决用户指的冗余。
- **否决 B（仅改 on_flow_start 不补 goal 来源）**：4 个 action 拿到空 goal，当下破坏行为。

## 接线后的 action 形态（统一模式）

```python
def do_gather(self, action_result: ActionResult) -> None:
    self.requestTargetFromReason(self._gather_with_target)

def _gather_with_target(self, success: bool) -> None:
    if not success:
        logger.warning("[%s][d=%s] 根因生成目标失败", self.title, self.deepth)
        self.flow_complete("目标生成失败", AEFlowCompletEvent.error)
        return
    # 原 do_gather 方法体（构造 payload + flow_send_request）
```
gather / execute / decompose / verify 同此模式。
