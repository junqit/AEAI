"""
AERoleExecute - 脚本执行能力 mixin。

固定流程：探测环境 → 选脚本类型 → 生成脚本 → 执行 → 验证 → 通过则完成，不通过则回到生成修正。
最多重试 MAX_ATTEMPTS 次，超过后取分数最高的结果返回并说明原因。
各步骤的具体操作（选 type/生成 script/评分 score）由对应步骤的独立 LLM 请求完成。
执行（_run_script）由程序在 generate 后自动触发，验证通过后直接完成。
"""
import logging
from dataclasses import field
from enum import Enum

from WorkFlows.FlowWork.AEFlowInfo import AE_IDENT, AE_CONTENT
from Tools.Excutor.AERuntimeExcutor import AEFunctional
from Roles.RoleBase.AERole import AERole
from Roles.RoleBase.AEAction.AEActionInfo import AEActionInfo
from Roles.RoleBase.Capability.AEDecomposeCapability import AEDecomposeCapability
from Roles.capability.execute.AEScriptStep import AEScriptStep
from Roles.capability.execute.AEScriptSystem import AEScriptSystem

logger = logging.getLogger(__name__)


class AERoleExecuteFunction(AEFunctional):
    """AERoleExecute 专属回包功能性方法名。"""
    receive_execute_target = "receive_execute_target"   # 根因生成目标回包接收
    handle_execute_decompose = "handle_execute_decompose"   # 拆解确认回包（可拆解→子 flow；不可拆解→脚本执行）
    receive_select_type = "receive_select_type"          # 选型回包（type）
    receive_generate = "receive_generate"                # 生成回包（script）
    receive_script_verify = "receive_script_verify"  # 脚本验证回包（score + reason）


class AEScriptType(str, Enum):
    """脚本类型常量枚举"""
    python = "python"
    shell = "shell"
    ruby = "ruby"


class AERoleExecute(AEDecomposeCapability, AERole):
    """脚本执行能力 mixin：生成总目标后先确认是否可拆解为多个子目标——可拆解则派子 flow，
    不可拆解（原子）则执行脚本（探测→选型→生成→执行→验证→完成/修正）。

    最多重试 MAX_ATTEMPTS 次，超过后取分数最高的结果返回并说明原因。
    本类继承 AEDecomposeCapability（拆解请求构建）。
    """

    VALID_TYPES = tuple(t.value for t in AEScriptType)
    PASS_SCORE = 80
    MAX_ATTEMPTS = 5

    type: str = ""
    env_info: str = ""
    env_detected: bool = False
    _attempts: int = 0
    _current_step: AEScriptStep = field(default_factory=AEScriptStep)
    _best_step: AEScriptStep = field(default_factory=AEScriptStep)

    # ==================== 流程入口 ====================

    # 流程入口：初始化后探测环境。
    def do_execute(self, action_result: AEActionInfo) -> None:
        self.requestTargetFromReason(AERoleExecuteFunction.receive_execute_target)

    # 接收根因生成目标回包，写入 goal 后请求确认是否可拆解为多个子目标（经 funcationkey 路由到本方法）
    def receive_execute_target(self, data) -> bool:
        if not self.apply_target_from_data(data):
            logger.warning("[%s][d=%s] 根因生成目标失败", self.title, self.deepth)
            self.flow_complete("目标生成失败")
            return True
        self.request_decompose(AERoleExecuteFunction.handle_execute_decompose)
        return True

    # 接收拆解回包：0→complete；1→更新 goal + 脚本执行；2+→start_subflows
    def handle_execute_decompose(self, data) -> bool:
        targets = self.parse_tasks(data)
        if not targets:
            self.flow_complete("无可执行任务")
            return True
        if len(targets) == 1:
            self.input.set_goal(targets[0])
            self.type = ""
            self.env_info = ""
            self.env_detected = False
            self._attempts = 0
            self._current_step = AEScriptStep()
            self._best_step = AEScriptStep()
            self._detect_env()
            return True
        self.start_subflows(self.targets_to_subflows(targets))
        return True

    # 探测环境：委托 AEScriptSystem 获取系统+脚本+库信息，完成后选脚本类型。
    def _detect_env(self) -> None:
        self.env_info = AEScriptSystem().get_env_info()
        self.env_detected = True
        logger.info("[%s][d=%s] 环境探测完成", self.title, self.deepth)
        self._request_select_type()

    # ==================== 各步骤独立 LLM 请求 ====================

    # 选型：请求 LLM 选脚本类型（python/shell/ruby）。
    def _request_select_type(self) -> None:
        from Context.Context.AELLMPayload import AELLMPayload, llm_generate
        out_schema = self.generateFlowOutput(AERoleExecuteFunction.receive_select_type, {
            "type": llm_generate("python / shell / ruby 之一"),
            "reason": llm_generate("简短理由"),
        })
        payload = AELLMPayload(out_schema=out_schema, deepth=self.deepth, temperature=0.3)
        payload.add_user_message(
            f"环境信息：\n{self.env_info}\n\n"
            "请根据当前目标与环境，选择最匹配的脚本类型，含以下字段：\n"
            "  - type：在 python / shell / ruby 中选择匹配的一种\n"
            "  - reason：简短说明为何该类型匹配"
        )
        logger.info("[%s][d=%s] 请求 LLM 选脚本类型", self.title, self.deepth)
        self.flow_send_request(payload)

    # 生成：请求 LLM 生成或修正脚本（重试时带上次完整错误信息 + 程序输出）。
    def _request_generate(self) -> None:
        from Context.Context.AELLMPayload import AELLMPayload, llm_generate
        out_schema = self.generateFlowOutput(AERoleExecuteFunction.receive_generate, {
            "script": llm_generate("可执行的脚本文本"),
            "timeout": llm_generate("脚本最长执行秒数（整数），超时即终止"),
        })
        payload = AELLMPayload(out_schema=out_schema, deepth=self.deepth, temperature=0.4)
        user_msg = (
            f"{AEScriptSystem().get_system_info()}\n"
            f"可写目录：{AEScriptSystem().get_work_dir()}\n\n"
            f"请用 {self.type} 编写一个可独立执行的脚本，达成当前目标并在 stdout 产出其预期结果：\n\n"
            "严格按以下结构输出，含：\n  - script：纯代码\n  - timeout：脚本最长执行秒数（整数），超时即终止\n\n"
            "要求：\n"
            "- 切实解决当前目标，不得拒绝或用占位符绕过\n"
            "- 不得捏造数据，所需数据须真实获取或计算\n"
            "- 可无人值守执行，禁止交互输入，参数硬编码或环境变量\n"
            "- 如需写文件，必须写入上述可写目录\n"
            "- stdout 只输出最终结果"
        )
        if self._attempts > 0:
            step = self._current_step
            error_parts = []
            error_parts.append(f"—— 第 {self._attempts} 次尝试失败，请根据以下信息修正脚本 ——")
            error_parts.append(f"脚本：\n{step.script}")
            if step.stdout:
                error_parts.append(f"执行输出（stdout）：\n{step.stdout}")
            if step.error:
                error_parts.append(f"错误信息（stderr/error）：\n{step.error}")
            if step.reason:
                error_parts.append(f"验证未通过原因：{step.reason}")
            error_parts.append("请根据错误信息修正脚本，或换一种方法。")
            user_msg += "\n\n" + "\n\n".join(error_parts)
        payload.add_user_message(user_msg)
        logger.info("[%s][d=%s] 请求 LLM 生成 %s 脚本（第 %d 次）", self.title, self.deepth, self.type, self._attempts + 1)
        self.flow_send_request(payload, include_llm_history=False)

    # 验证：请求 LLM 评判执行结果（0-100）。
    def _request_verify(self) -> None:
        from Context.Context.AELLMPayload import AELLMPayload, llm_generate
        out_schema = self.generateFlowOutput(AERoleExecuteFunction.receive_script_verify, {
            "score": llm_generate("0-100 整数分值"),
            "reason": llm_generate("不达标原因；达标留空"),
        })
        payload = AELLMPayload(out_schema=out_schema, deepth=self.deepth, temperature=0.3)
        payload.add_user_message(
            f"执行结果：\n{self._current_step.output}\n\n"
            "请根据当前目标，评判执行结果是否达成当前目标，含以下字段：\n"
            "  - score：0 到 100 的整数分值（100 为完全符合）\n"
            "  - reason：若不达标，给出原因；达标则留空\n"
            "须通读全部执行结果综合判断，不得只看开头即下结论。"
        )
        logger.info("[%s][d=%s] 请求 LLM 验证脚本执行结果", self.title, self.deepth)
        self.flow_send_request(payload, include_llm_history=False)

    # ==================== 各步骤回包 ====================

    # 选型回包：存 type 后请求生成脚本。
    def receive_select_type(self, data: dict) -> bool:
        if not isinstance(data, dict):
            data = {}
        type_value = data.get("type")
        type_value = type_value.value if isinstance(type_value, AEScriptType) else type_value
        if type_value not in self.VALID_TYPES:
            logger.warning("[%s][d=%s] 选型 type=%r 非法，默认 python", self.title, self.deepth, type_value)
            type_value = "python"
        self.type = type_value
        logger.info("[%s][d=%s] 选定脚本类型: %s", self.title, self.deepth, self.type)
        self._request_generate()
        return True

    # 生成回包：执行脚本后请求验证。
    def receive_generate(self, data: dict) -> bool:
        script = data.get("script") if isinstance(data, dict) else None
        if script is None and isinstance(data, str):
            script = data
        script = (script or "").strip()
        if not script:
            logger.warning("[%s][d=%s] 生成脚本为空，重新生成", self.title, self.deepth)
            self._request_generate()
            return True
        timeout = self._parse_timeout(data.get("timeout") if isinstance(data, dict) else None)
        self._current_step = AEScriptStep(script=script)
        self._run_script(script, timeout)
        return True

    # 解析 LLM 给出的超时秒数；非法/缺失回退 30，限制 1-600
    @staticmethod
    def _parse_timeout(value) -> float:
        try:
            n = int(value)
        except (TypeError, ValueError):
            return 30
        return max(1, min(600, n))

    # 脚本验证回包：通过则完成；不通过则记录最佳 + 重试或取最佳返回
    def receive_script_verify(self, data: dict) -> bool:
        if not isinstance(data, dict):
            data = {}
        self._current_step.apply_verify_result(data)
        if self._current_step.passed:
            self._complete()
            return True
        # 未通过：记录最佳结果
        if self._current_step.score > self._best_step.score:
            self._best_step = AEScriptStep(
                script=self._current_step.script,
                stdout=self._current_step.stdout,
                error=self._current_step.error,
                score=self._current_step.score,
                reason=self._current_step.reason,
            )
        self._attempts += 1
        if self._attempts >= self.MAX_ATTEMPTS:
            logger.warning("[%s][d=%s] 脚本 %d 次未通过验证，取最高分 %d 的结果返回",
                           self.title, self.deepth, self._attempts, self._best_step.score)
            self._complete_best()
        else:
            self._request_generate()
        return True

    # ==================== 执行与完成 ====================

    # 执行脚本；结果回填后请求验证。
    def _run_script(self, script: str, timeout: float = 30) -> None:
        import subprocess
        from Tools.Scrips.AEScriptRunner import get_runner
        try:
            runner = get_runner(self.type)
            self._current_step.stdout = runner.run(script, timeout=timeout)
        except subprocess.TimeoutExpired as e:
            partial = ((e.stdout or "") + (("\n-- stderr --\n" + (e.stderr or "")) if e.stderr else "")).strip()
            self._current_step.error = f"脚本执行超时（{timeout}s）"
            self._current_step.reason = (f"程序输出：\n{partial}\n" if partial else "") + f"脚本执行超时（{timeout}s）"
            logger.error("[%s][d=%s] 脚本执行超时(type=%s, timeout=%ss)", self.title, self.deepth, self.type, timeout)
        except Exception as e:
            self._current_step.error = str(e)
            logger.error("[%s][d=%s] 脚本执行失败(type=%s): %s", self.title, self.deepth, self.type, self._current_step.error)
        # script + 执行结果作为一次完整 LLM response 记入 flowContext.llm_history（验证方经历史上下文可见）
        self.flow_context.record_llm_response(f"{script}\n程序输出：\n{self._current_step.output}")
        self._request_verify()

    # 以执行结果完成本 flow。
    def _complete(self) -> None:
        results = self._current_step.stdout if self._current_step.stdout else ""
        if not results:
            logger.warning("[%s][d=%s] 脚本未通过验证，以错误完成", self.title, self.deepth)
            self.flow_complete("脚本执行未通过验证")
            return
        self.flow_complete(results)

    # 超过 MAX_ATTEMPTS：取分数最高的结果返回并说明原因。
    def _complete_best(self) -> None:
        results = self._best_step.stdout if self._best_step.stdout else ""
        reason = self._best_step.reason or "未通过验证"
        if not results:
            self.flow_complete(f"脚本 {self.MAX_ATTEMPTS} 次尝试均未通过验证（最高分 {self._best_step.score}）：{reason}")
        else:
            self.flow_complete(f"{results}\n\n（注：脚本 {self.MAX_ATTEMPTS} 次尝试，最高分 {self._best_step.score}/100，未完全通过验证。原因：{reason}）")
