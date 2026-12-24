"""AERoleExecute - 脚本执行能力 mixin。

固定流程：探测环境 → 选脚本类型 → 生成脚本 → 执行 → 验证 → 通过则完成，不通过则回到生成修正。
各步骤的具体操作（选 script_type/生成 script/评分 score）由对应步骤的独立 LLM 请求完成。
执行（_run_script）由程序在 generate 后自动触发，验证通过后直接完成。
"""
import logging
from typing import Optional

from Context.Context.AELLMPayload import AELLMPayload
from WorkFlows.FlowWork.AEFlowInfo import AE_IDENT, AE_CONTENT
from WorkFlows.FlowWork.AEFlowOutput import AEFlowCompleteResult
from Tools.Excutor.AERuntimeExcutor import AEFunctional
from Tools.Scrips.AEScriptRunner import AEScriptType
from Roles.RoleBase.AERole import AERole
from Roles.RoleBase.AEAction.AEActionInfo import AEActionInfo
from Roles.capability.execute.Script.AEScript import AEScript
from Roles.capability.execute.Script.AEScriptSystem import AEScriptSystem

logger = logging.getLogger(__name__)


class AERoleExecuteFunction(AEFunctional):
    """AERoleExecute 专属回包功能性方法名。"""
    receive_execute_target = "receive_execute_target"   # 根因生成目标回包接收
    receive_select_type = "receive_select_type"          # 选型回包（script_type）
    receive_generate = "receive_generate"                # 生成回包（script）
    receive_script_verify = "receive_script_verify"  # 脚本验证回包（score + reason）
    receive_summary = "receive_summary"              # 脚本验证通过后总结回包
    receive_failure_summary = "receive_failure_summary"  # 脚本多次未通过验证后失败原因回包


class AERoleExecute(AERole):
    """脚本执行能力 mixin：生成目标后直接执行脚本（探测→选型→生成→执行→验证→完成/修正）。

    流程：do_execute → requestTargetFromReason → receive_execute_target → _detect_env →
    _request_select_type → _request_generate → _run_script → _request_verify → _summarize_step_result。
    """

    VALID_TYPES = tuple(t.value for t in AEScriptType)
    MAX_ATTEMPTS = 3

    # 脚本类型、执行步骤与已执行次数均由 AEScript 记录
    _script: Optional[AEScript] = None

    # ==================== 流程入口 ====================

    # 流程入口：初始化后探测环境。
    def do_execute(self, action_result: AEActionInfo) -> None:
        self.requestTargetFromReason(AERoleExecuteFunction.receive_execute_target)

    # 接收根因生成目标回包，写入 goal 后重置状态并探测环境（经 funcationkey 路由到本方法）
    def receive_execute_target(self, data) -> bool:
        if not self.apply_target_from_data(data):
            return True
        self._script = None
        self._detect_env()
        return True

    # 探测环境（AEScriptSystem 为单例，首次构造时完成探测），完成后选脚本类型。
    def _detect_env(self) -> None:
        AEScriptSystem()
        logger.info("[%s][d=%s] 环境探测完成", self.title, self.deepth)
        self._request_select_type()

    # ==================== 选脚本类型 ====================

    # 选型：请求 LLM 选脚本类型（python/shell/ruby）。
    def _request_select_type(self) -> None:
        from Context.Context.AELLMPayload import AELLMPayload, llm_generate
        out_schema = self.generateFlowOutput(AERoleExecuteFunction.receive_select_type, {
            "script_type": llm_generate("选择的脚本类型"),
            "need_write": llm_generate("是否需要写文件或数据"),
            "choice_reason": llm_generate("选择的原因"),
        })
        payload = AELLMPayload(out_schema=out_schema, deepth=self.deepth, temperature=0.3)
        # 当前系统信息与各脚本类型的信息各自作为独立的 system message
        system = AEScriptSystem()
        payload.add_system_message(system.get_system_info())
        payload.add_system_message("已安装的脚本类型：" + self._build_scripts_info(system.get_scripts_info()))
        payload.add_user_message("根据当前系统、脚本、工具链，选择准确快速完成【当前任务】的脚本类型。")
        logger.info("[%s][d=%s] 请求 LLM 选脚本类型", self.title, self.deepth)
        self.flow_send_request(payload)

    # 拼接各已安装脚本类型的信息：脚本名称、版本、解释器路径、全部已安装工具包
    @staticmethod
    def _build_scripts_info(scripts_info: dict) -> str:
        items = []
        for name, info in scripts_info.items():
            if not info["path"]:
                continue
            details = [f"脚本名称 {name}"]
            if info["version"]:
                details.append(f"版本 {info['version']}")
            details.append(f"路径 {info['path']}")
            if info["libs"]:
                details.append(f"工具包 {', '.join(info['libs'])}")
            items.append("，".join(details))
        return "；".join(items)

    # 选型回包：按选定的脚本类型与是否需要写文件创建 AEScript，再请求生成脚本。
    def receive_select_type(self, data: dict) -> bool:
        if not isinstance(data, dict):
            data = {}
        script_type = data.get("script_type")
        script_type = script_type.value if isinstance(script_type, AEScriptType) else script_type
        if not script_type:
            self.flow_complete("生成 '脚本类型'，llm 未返回", AEFlowCompleteResult.error)
            return True
        if script_type not in self.VALID_TYPES:
            self.flow_complete(f"生成 '脚本类型'，llm 返回非法值：{script_type}", AEFlowCompleteResult.error)
            return True
        self._script = AEScript(script_type, write=self._parse_write(data.get("need_write")))
        logger.info("[%s][d=%s] 选定脚本类型: %s，是否需要写文件: %s", self.title, self.deepth, self._script.script_type, self._script.write)
        self._request_generate()
        return True

    # 解析 LLM 返回的“是否需要写文件”：布尔值原样使用，字符串按常见的肯定写法判断，其他为 False
    @staticmethod
    def _parse_write(value) -> bool:
        if isinstance(value, bool):
            return value
        return str(value or "").strip().lower() in ("true", "yes", "y", "1", "是", "需要")

    # ==================== 生成并执行脚本 ====================

    # 生成：请求 LLM 生成或修正脚本（重试时带上次失败原因 + 程序输出）。
    def _request_generate(self) -> None:
        from Context.Context.AELLMPayload import AELLMPayload, llm_generate
        out_schema = self.generateFlowOutput(AERoleExecuteFunction.receive_generate, {
            "script": llm_generate("可执行的脚本文本"),
            "timeout": llm_generate("脚本最长执行秒数（整数），超时即终止"),
        })
        payload = AELLMPayload(out_schema=out_schema, deepth=self.deepth, temperature=0.2)
        user_msg = (
            f"脚本背景信息：{self._script.get_background_info()}\n\n"
            "根据脚本背景信息，编写完成【当前任务】的脚本，日志与结论通过 stdout 输出。"
        )
        attempts = self._script.get_attempts()
        if attempts > 0:
            user_msg += (
                f"\n\n—— 第 {attempts} 次尝试未通过验证，修正脚本 ——\n"
                f"{self._script.get_last_step().to_prompt()}"
            )
        payload.add_user_message(user_msg)
        logger.info(
            "[%s][d=%s] 请求 LLM 生成 %s 脚本（第 %d 次）",
            self.title, self.deepth, self._script.script_type, attempts + 1,
        )
        self.flow_send_request(payload, include_llm_history=False)

    # 生成回包：执行脚本后请求验证。
    def receive_generate(self, data: dict) -> bool:
        script = data.get("script") if isinstance(data, dict) else None
        if script is None and isinstance(data, str):
            script = data
        script = (script or "").strip()
        if not script:
            self.flow_complete("生成 '脚本'，llm 未返回", AEFlowCompleteResult.error)
            return True
        timeout = self._parse_timeout(data.get("timeout") if isinstance(data, dict) else None)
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

    # 执行脚本：由 AEScript 执行并记录本次步骤，随后请求验证。
    def _run_script(self, script: str, timeout: float = 30) -> None:
        self._script.run(script, timeout)
        step = self._script.get_last_step()
        if step.error:
            logger.error("[%s][d=%s] 脚本执行失败(script_type=%s): %s", self.title, self.deepth, self._script.script_type, step.error)
        # script + 执行结果作为一次完整 LLM response 记入 flowContext.llm_history（验证方经历史上下文可见）
        self.flow_context.record_llm_response(f"{script}\n程序输出：\n{step.output}")
        self._request_verify()

    # ==================== 验证执行结果 ====================

    # 验证：请求 LLM 评判执行结果（0-100）。
    def _request_verify(self) -> None:
        from Context.Context.AELLMPayload import AELLMPayload, llm_generate
        out_schema = self.generateFlowOutput(AERoleExecuteFunction.receive_script_verify, {
            "score": llm_generate("0-100 整数分值，100 为完全符合"),
            "reason": llm_generate("不达标原因；达标留空"),
        })
        payload = AELLMPayload(out_schema=out_schema, deepth=self.deepth, temperature=0.2)
        step = self._script.get_last_step()
        payload.add_user_message(
            "评判执行结果是否达成【当前任务】。\n"
            "按执行脚本与执行结果进行真实公正评分，通读脚本与结果综合判断，不只看结果即下结论。\n\n"
            f"执行脚本：\n{step.script}\n\n"
            f"执行结果：\n{step.output}"
        )
        logger.info("[%s][d=%s] 请求 LLM 验证脚本执行结果", self.title, self.deepth)
        self.flow_send_request(payload, include_llm_history=False)

    # 脚本验证回包：通过则直接完成；不通过且未达上限则修正重试；达上限则完成并提示需向下拆解
    def receive_script_verify(self, data: dict) -> bool:
        if not isinstance(data, dict):
            data = {}
        step = self._script.get_last_step()
        if not step.apply_verify_result(data):
            self.flow_complete("生成 '评分'，llm 未返回", AEFlowCompleteResult.error)
            return True
        if step.passed:
            self._summarize_step_result()
        elif self._script.get_attempts() >= self.MAX_ATTEMPTS:
            self._summarize_failure()
        else:
            self._request_generate()
        return True

    # ==================== 总结执行结果 ====================

    # 验证通过后请求 LLM 汇总脚本执行结论；已有执行结果时 LLM 据其总结。
    def _summarize_step_result(self) -> None:
        from Context.Context.AELLMPayload import AELLMPayload, llm_generate
        # 输出结构沿用 flow 自身的 out_schema，只把 content 字段的说明换成对结论的要求
        out_data = dict(self.output.out_schema)
        if AE_CONTENT in out_data:
            out_data[AE_CONTENT] = llm_generate("结论性表述，准确连贯；结果数据如实照搬，不脱敏、不篡改、不重写，完整、无丢失")
        out_schema = self.generateFlowOutput(AERoleExecuteFunction.receive_summary, out_data)
        payload = AELLMPayload(out_schema=out_schema, deepth=self.deepth, temperature=0.5)
        user_msg = "根据【当前任务】整理成 LLM 易于理解的结论。"
        step = self._script.get_last_step()
        if step.output:
            user_msg += f"\n\n程序执行结果：\n{step.output}"
        payload.add_user_message(user_msg)
        self.flow_send_request(payload)

    # 脚本执行结论回包：取 content 直接完成 flow
    def receive_summary(self, data: dict) -> bool:
        answer = ""
        if isinstance(data, dict):
            answer = data.get(AE_CONTENT, "") or ""
        elif isinstance(data, str):
            answer = data
        self.flow_complete(answer)
        return True

    # 多次未通过验证时，请求 LLM 说明脚本类型与各次未通过验证的原因
    def _summarize_failure(self) -> None:
        from Context.Context.AELLMPayload import AELLMPayload, llm_generate
        out_data = dict(self.output.out_schema)
        if AE_CONTENT in out_data:
            out_data[AE_CONTENT] = llm_generate(f"脚本类型 {self._script.script_type}，使用过的方法，以及这些方法未能完成的内容，只陈述事实，供上级任务再次选择行动时参考")
        out_schema = self.generateFlowOutput(AERoleExecuteFunction.receive_failure_summary, out_data)
        payload = AELLMPayload(out_schema=out_schema, deepth=self.deepth, temperature=0.5)
        attempts = "\n\n".join(f"第 {i} 次：\n{step.to_prompt()}" for i, step in enumerate(self._script.get_steps(), 1))
        user_msg = (
            f"【当前任务】的 {self._script.script_type} 脚本执行 {self._script.get_attempts()} 次，均未通过验证。"
            f"\n\n各次执行情况：\n{attempts}"
        )
        payload.add_user_message(user_msg)
        self.flow_send_request(payload)

    # 失败原因回包：以说明的原因完成 flow；LLM 未返回时使用默认说明
    def receive_failure_summary(self, data: dict) -> bool:
        summary = ""
        if isinstance(data, dict):
            summary = str(data.get(AE_CONTENT, "") or "").strip()
        elif isinstance(data, str):
            summary = data.strip()
        if not summary:
            summary = f"【当前任务】的 {self._script.script_type} 脚本执行 {self._script.get_attempts()} 次，均未通过验证。"
        self.flow_complete(summary, AEFlowCompleteResult.error)
        return True
