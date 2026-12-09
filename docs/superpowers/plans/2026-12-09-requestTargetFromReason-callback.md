# requestTargetFromReason 回调化 + 下放到各 Action Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `requestTargetFromReason` 改回调驱动并从 `on_flow_start` 下放到真正需要 goal 的 4 个 action（gather/execute/decompose/verify）内部按需调用；收拢到 `AERoleBase`，删 `AERoleOptimize` 副本。

**Architecture:** `on_flow_start` born_action 分支直接 `_execute_born_action()` 分发。`requestTargetFromReason(callback)` 存回调、发 LLM 请求（payload 不变）；`receiveTargetFromReason` 存 goal 后以 `bool(goal)` 判成功、调 `callback(success)`，不再自己调 `_execute_born_action()`。4 个 action 的 `do_X` 入口调 `self.requestTargetFromReason(self._X_with_target)`；`_X_with_target(success)` 成功跑原方法体、失败 `flow_complete("目标生成失败", error)`。clarify/optimize/complete/answer 不动。路由按 `AE_funcationkey` 字符串经 `self.excutor.exec` 分发，删 Optimize 覆盖后同名字符串经 MRO 落到 Base，不变。

**Tech Stack:** Python 3.12，无依赖变更；`logging` + 项目内 `AELLMPayload`/`AEFunctional`/`AEFlowCompletEvent`。

**Spec:** `docs/superpowers/specs/2026-12-09-requestTargetFromReason-callback-design.md`

## Global Constraints

- 回调签名 `Optional[Callable[[bool], None]] = None`，与 `request_action_catalog` 一致。
- 成功判据 = goal 非空（`bool(self.input.get_goal())`）。
- 不改任何 LLM prompt 文案；不对空 goal 自动重试（失败即 `flow_complete` error）。
- 只接 4 个 action（gather/execute/decompose/verify）；clarify/optimize/complete/answer 不动。
- `AERoleOptimize` 的 `requestTargetFromReason`/`receiveTargetFromReason`/`AERoleOptimizeFunction.receiveTargetFromReason` 常量一并删除。
- 仓库无 flow 层测试框架；验证 = 编译 + 导入。
- **原子改动**：receiveTargetFromReason 不再调 `_execute_born_action`、on_flow_start 改直调 `_execute_born_action`、4 个 action 接线——三者缺一即卡死或循环，必须同一次提交。

## Review Focus

1. **空 goal 回包**：`receiveTargetFromReason` 判失败 → `_X_with_target(False)` → `flow_complete("目标生成失败", error)`，不跑原方法体。
2. **goal 已存在**：born_action 子 flow content 为空、goal 入口必空，`requestTargetFromReason` 总被触发；complete/answer 在父 flow 上 goal 已存在、未接线、走原路径。
3. **`data` 为字符串**：`receiveTargetFromReason` 已有 `isinstance(data, str)` 兜底，`bool(goal)` 判定不变。
4. **callback=None**：基类方法独立调用且不传回调时 continuation 丢失（flow 停住）；可接受——4 个 action 必传。
5. **MRO 路由**：删 Optimize 覆盖后 `self.receiveTargetFromReason` 经 MRO 落到 `AERoleBase`，`AE_funcationkey="receiveTargetFromReason"` 字符串路由不变。
6. **do_decompose 既有 fallback**：原 body `if not subtasks: self.requestWorkflow(); return` 迁入 `_decompose_with_target` 后行为不变（goal 生成在先、拆解逻辑在后）。

---

### Task 1: requestTargetFromReason 回调化 + 下放 4 个 action（原子）

**Files:**
- Modify: `AEIQ/Roles/RoleBase/AERoleBase.py`（`__init__` 加字段；`requestTargetFromReason` 加回调；`receiveTargetFromReason` 改回调驱动）
- Modify: `AEIQ/Roles/capability/optimize/AERoleOptimize.py`（删两方法 + 常量）
- Modify: `AEIQ/Roles/AEOrchestrator.py`（`on_flow_start` born 分支直调 `_execute_born_action`）
- Modify: `AEIQ/Roles/capability/gather/AERoleGather.py`（`do_gather` 接线 + `_gather_with_target`）
- Modify: `AEIQ/Roles/capability/execute/AERoleExecute.py`（`do_execute` 接线 + `_execute_with_target`）
- Modify: `AEIQ/Roles/capability/decompose/AERoleDecompose.py`（`do_decompose` 接线 + `_decompose_with_target`）
- Modify: `AEIQ/Roles/capability/verify/AERoleVerify.py`（`do_verify` 接线 + `_verify_with_target`；补 `AEFlowCompletEvent` 导入）

**Interfaces:**
- Consumes: `AEFlowCompletEvent`（AEOrchestrator/gather/decompose/execute 已导入；verify 需补）、`Callable`/`Optional`（AERoleBase 已导入）
- Produces: `AERoleBase.requestTargetFromReason(callback: Optional[Callable[[bool], None]] = None) -> None`、`AERoleBase.receiveTargetFromReason(data: dict) -> bool`（回调驱动）；4 个 action 的 `do_X(action_result)` → 调 `requestTargetFromReason(self._X_with_target)`，`_X_with_target(success: bool) -> None` 含原 body + 失败 error。

- [ ] **Step 1: `AERoleBase.__init__` 加 `_target_callback`**

在 `self._catalog_callback` 之后加 `self._target_callback: Optional[Callable[[bool], None]] = None`。

- [ ] **Step 2: `AERoleBase.requestTargetFromReason` 加回调参数**

签名 `def requestTargetFromReason(self, callback: Optional[Callable[[bool], None]] = None) -> None:`；方法体首行 `self._target_callback = callback`；payload 构造与 `flow_send_request` 不变。

- [ ] **Step 3: `AERoleBase.receiveTargetFromReason` 改回调驱动**

存 goal 逻辑不变；删 `self._execute_born_action()`；加 `success = bool(self.input.get_goal() if self.input else goal)`；logger.info 后 `if self._target_callback is not None: self._target_callback(success)`；`return True`。

- [ ] **Step 4: 删 `AERoleOptimize` 副本**

删 `AERoleOptimizeFunction.receiveTargetFromReason` 常量行、`requestTargetFromReason` 方法（含上方两行注释）、`receiveTargetFromReason` 方法。保留 `receiveOptimizeInput`/`receivePromptTemplate`。

- [ ] **Step 5: `AEOrchestrator.on_flow_start` born 分支直调分发**

`self.requestTargetFromReason()` → `self._execute_born_action()`。

- [ ] **Step 6: 接线 `do_gather`**

`do_gather` 方法体整体迁出；新 `do_gather(self, action_result)` 只剩 `self.requestTargetFromReason(self._gather_with_target)`；新增 `_gather_with_target(self, success: bool) -> None`：失败分支 `logger.warning + flow_complete("目标生成失败", AEFlowCompletEvent.error) + return`，成功分支放原 body（`AERoleGather.py:27-36` 的 out_schema/payload/add_user_message/flow_send_request）。`AEFlowCompletEvent` 已导入。

- [ ] **Step 7: 接线 `do_execute`**

同 Step 6 模式。`do_execute(self, action_result)` → `self.requestTargetFromReason(self._execute_with_target)`；`_execute_with_target(self, success: bool)`：失败 error+return，成功放原 body（`AERoleExecute.py:57-62` 的置位 + `self._detect_env()`）。`AEFlowCompletEvent` 已导入。

- [ ] **Step 8: 接线 `do_decompose`**

同 Step 6 模式。`do_decompose(self, action_result)` → `self.requestTargetFromReason(self._decompose_with_target)`；`_decompose_with_target(self, success: bool)`：失败 error+return，成功放原 body（`AERoleDecompose.py:76-93`，含 `if not subtasks: self.requestWorkflow(); return` 等既有早退）。`AEFlowCompletEvent` 已导入。

- [ ] **Step 9: 接线 `do_verify`（补导入）**

`AERoleVerify.py` 顶部加 `from WorkFlows.FlowWork.AEFlowDelegate import AEFlowCompletEvent`。同 Step 6 模式：`do_verify(self, action_result)` → `self.requestTargetFromReason(self._verify_with_target)`；`_verify_with_target(self, success: bool)`：失败 error+return，成功放原 body（`AERoleVerify.py:27-33` 的 out_schema/payload/flow_send_request）。

- [ ] **Step 10: 编译 + 导入验证**

Run: `python -m py_compile AEIQ/Roles/RoleBase/AERoleBase.py AEIQ/Roles/capability/optimize/AERoleOptimize.py AEIQ/Roles/AEOrchestrator.py AEIQ/Roles/capability/gather/AERoleGather.py AEIQ/Roles/capability/execute/AERoleExecute.py AEIQ/Roles/capability/decompose/AERoleDecompose.py AEIQ/Roles/capability/verify/AERoleVerify.py && python -c "from Roles.AEOrchestrator import AEOrchestrator; print('ok')"`
Expected: 退出 0，末行 `ok`。

- [ ] **Step 11: 提交**

```bash
git add AEIQ/Roles/RoleBase/AERoleBase.py AEIQ/Roles/capability/optimize/AERoleOptimize.py AEIQ/Roles/AEOrchestrator.py AEIQ/Roles/capability/gather/AERoleGather.py AEIQ/Roles/capability/execute/AERoleExecute.py AEIQ/Roles/capability/decompose/AERoleDecompose.py AEIQ/Roles/capability/verify/AERoleVerify.py docs/superpowers/specs/2026-12-09-requestTargetFromReason-callback-design.md docs/superpowers/plans/2026-12-09-requestTargetFromReason-callback.md
git commit -m "refactor: requestTargetFromReason 回调化并下放到各 action

- requestTargetFromReason 接受 callback，receiveTargetFromReason 改回调驱动
- on_flow_start born 分支直调 _execute_born_action，不再前置统一生成 goal
- gather/execute/decompose/verify 入口各自 requestTargetFromReason，回调驱动正事，失败 flow_complete error
- 删除 AERoleOptimize 重复副本与常量，AERoleBase 为正本

Co-Authored-By: Claude Code <noreply@anthropic.com>"
```
