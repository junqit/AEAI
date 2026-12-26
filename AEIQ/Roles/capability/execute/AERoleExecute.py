"""AERoleExecute - 脚本执行能力 mixin。

流程分三步：规划、执行、验证。
规划：LLM 根据任务与环境给出完成任务的步骤、是否写文件、完成标准。
执行：LLM 给出脚本类型、脚本代码与超时时间；程序运行脚本。
验证：LLM 按完成标准编写验证脚本，程序运行它得到任务的实际结果；再由 LLM 对照完成标准判断是否达成。
未达成则修正脚本，最多执行 MAX_ATTEMPTS 次。
"""
from common.AELLMEnums import AELLMDataType
import logging
from typing import Optional

from Context.Context.AELLMPayload import AELLMPayload, llm_placeholder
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
    receive_plan = "receive_plan"                              # 规划回包（steps + write + completion）
    receive_generate = "receive_generate"                      # 生成回包（script_type + script + timeout）
    receive_script_verify = "receive_script_verify"            # 验证结论回包（passed + reason）
    receive_verify_script = "receive_verify_script"            # 验证脚本回包（script_type + verify_script + timeout）
    receive_summary = "receive_summary"                        # 验证达成后总结回包


class AERoleExecute(AERole):
    """脚本执行能力 mixin：规划 → 执行 → 验证，验证未达成时修正脚本。

    流程：do_execute → _detect_env → _request_plan → receive_plan → _request_generate → receive_generate →
    _run_script → _request_verify_script → receive_verify_script → _request_verify_judgement →
    receive_script_verify → _summarize_step_result。
    """

    VALID_TYPES = tuple(t.value for t in AEScriptType)
    MAX_ATTEMPTS = 3

    # 本次执行的规划：完成任务的步骤、是否写文件、完成标准
    _plan: Optional[dict] = None
    # 执行步骤与已执行次数由 AEScript 记录，在第一次生成脚本后创建
    _script: Optional[AEScript] = None

    # ==================== 流程入口 ====================

    # 流程入口：重置状态后进入规划；【当前任务】沿用本 flow 已有的目标。
    def do_execute(self, action_result: AEActionInfo) -> None:
        self._plan = None
        self._script = None
        self._detect_env()

    # 探测环境（AEScriptSystem 为单例，首次构造时完成探测），完成后请求规划。
    def _detect_env(self) -> None:
        AEScriptSystem()
        logger.info("[%s][d=%s] 环境探测完成", self.title, self.deepth)
        self._request_plan()

    # 当前系统信息与各脚本类型的信息，各自作为独立的 system message
    @staticmethod
    def _add_environment(payload: AELLMPayload) -> None:
        system = AEScriptSystem()
        payload.add_system_message(system.get_system_info())
        payload.add_system_message("已安装的脚本类型：" + AERoleExecute._build_scripts_info(system.get_scripts_info()))

    # 拼接各已安装脚本类型的信息：脚本名称、版本、解释器路径、已安装工具包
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
                details.append("工具包 " + ", ".join(info["libs"]))
            items.append("，".join(details))
        return "；".join(items)

    # ==================== 第一步：规划 ====================

    # 规划：请求 LLM 给出完成任务的步骤、是否写文件、完成标准。
    def _request_plan(self) -> None:
        out_schema = self.generateFlowOutput(AERoleExecuteFunction.receive_plan, {
            "steps": llm_placeholder(AELLMDataType.string),
            "write": llm_placeholder(AELLMDataType.boolean),
            "completion": llm_placeholder(AELLMDataType.string),
        })
        payload = AELLMPayload(out_schema=out_schema, deepth=self.deepth, temperature=0.3)
        self._add_environment(payload)
        payload.add_user_message(
            "根据【当前任务】、当前系统和已安装的脚本，制定完成【当前任务】的方案。\n"
            "必须填写以下三个字段，缺一不可：\n"
            "- steps：完成任务的步骤，按执行顺序列出\n"
            "- write：是否需要写文件或数据\n"
            "- completion：判断任务是否完成的标准，必须可以通过实际结果检查，例如产出文件的数量与位置"
        )
        logger.info("[%s][d=%s] 请求 LLM 规划任务", self.title, self.deepth)
        self.flow_send_request(payload)

    # 规划回包：保存规划，随后请求生成脚本。
    def receive_plan(self, data: dict) -> bool:
        if not isinstance(data, dict):
            data = {}
        steps = str(data.get("steps", "") or "").strip()
        completion = str(data.get("completion", "") or "").strip()
        if not steps or not completion:
            missing = "任务步骤" if not steps else "完成标准"
            self.flow_complete(f"生成 '{missing}'，llm 未返回", AEFlowCompleteResult.error)
            return True
        self._plan = {
            "steps": steps,
            "write": self._parse_write(data.get("write")),
            "completion": completion,
        }
        logger.info("[%s][d=%s] 规划完成，是否需要写文件: %s", self.title, self.deepth, self._plan["write"])
        self._request_generate()
        return True

    # 解析 LLM 返回的“是否需要写文件”：布尔值原样使用，字符串按常见的肯定写法判断，其他为 False
    @staticmethod
    def _parse_write(value) -> bool:
        if isinstance(value, bool):
            return value
        return str(value or "").strip().lower() in ("true", "yes", "y", "1", "是", "需要")

    # ==================== 第二步：执行 ====================

    # 生成：请求 LLM 给出脚本类型、脚本与超时时间；重试时附带上次的脚本、实际结果与未达成的原因。
    def _request_generate(self) -> None:
        out_schema = self.generateFlowOutput(AERoleExecuteFunction.receive_generate, {
            "script_type": llm_placeholder(AELLMDataType.string),
            "script": llm_placeholder(AELLMDataType.string),
            "timeout": llm_placeholder(AELLMDataType.integer),
        })
        payload = AELLMPayload(out_schema=out_schema, deepth=self.deepth, temperature=0.4)
        self._add_environment(payload)
        user_msg = (
            "根据下面的方案，编写完成【当前任务】的脚本，日志与结论通过 stdout 输出。\n\n"
            "方案：\n"
            f"- 步骤：{self._plan['steps']}\n"
            f"- 完成标准：{self._plan['completion']}\n"
        )
        if self._plan["write"]:
            user_msg += f"- 文件写入可写目录 {AEScriptSystem().get_work_dir()}，每个文件的文件名必须唯一，不得覆盖其他文件\n"
        user_msg += (
            "\n必须填写以下三个字段，缺一不可：\n"
            "- script_type：脚本类型，取自已安装的脚本类型\n"
            "- script：脚本代码\n"
            "- timeout：脚本最长执行秒数，整数，超时即终止"
        )
        attempts = self._script.get_attempts() if self._script else 0
        if attempts > 0:
            user_msg += f"\n\n—— 第 {attempts} 次尝试未达成，修正脚本 ——\n{self._script.get_last_step().to_prompt()}"
        payload.add_user_message(user_msg)
        logger.info("[%s][d=%s] 请求 LLM 生成脚本（第 %d 次）", self.title, self.deepth, attempts + 1)
        self.flow_send_request(payload, include_llm_history=False)

    # 生成回包：按给出的脚本类型运行脚本。
    def receive_generate(self, data: dict) -> bool:
        if not isinstance(data, dict):
            data = {}
        type_value = data.get("script_type")
        type_value = type_value.value if isinstance(type_value, AEScriptType) else type_value
        if type_value not in self.VALID_TYPES:
            self.flow_complete(f"生成 '脚本类型'，llm 未返回或返回非法值：{type_value}", AEFlowCompleteResult.error)
            return True
        script = str(data.get("script", "") or "").strip()
        if not script:
            self.flow_complete("生成 '脚本'，llm 未返回", AEFlowCompleteResult.error)
            return True
        if self._script is None:
            self._script = AEScript(type_value, write=self._plan["write"])
        # 修正时允许更换脚本类型，执行步骤与次数记录保持不变
        self._script.script_type = type_value
        timeout = self._parse_timeout(data.get("timeout"))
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

    # 运行脚本：由 AEScript 执行并记录本次步骤，随后请求编写验证脚本。
    def _run_script(self, script: str, timeout: float = 30) -> None:
        self._script.run(script, timeout)
        step = self._script.get_last_step()
        if step.error:
            logger.error("[%s][d=%s] 脚本执行失败(type=%s): %s", self.title, self.deepth, self._script.script_type, step.error)
        self._request_verify_script()

    # ==================== 第三步：验证 ====================

    # 验证脚本：请求 LLM 按完成标准编写检查实际结果的脚本。
    def _request_verify_script(self) -> None:
        out_schema = self.generateFlowOutput(AERoleExecuteFunction.receive_verify_script, {
            "script_type": llm_placeholder(AELLMDataType.string),
            "verify_script": llm_placeholder(AELLMDataType.string),
            "timeout": llm_placeholder(AELLMDataType.integer),
        })
        payload = AELLMPayload(out_schema=out_schema, deepth=self.deepth, temperature=0.3)
        self._add_environment(payload)
        step = self._script.get_last_step()
        payload.add_user_message(
            "根据完成标准，编写检查任务实际结果的验证脚本，并运行它得到实际情况。\n"
            "验证脚本直接检查任务产生的实际结果，例如磁盘上的文件，不以任务脚本打印的内容为依据；"
            "只读取并输出实际情况，不修改任何文件。\n"
            "必须填写以下三个字段，缺一不可：\n"
            "- script_type：脚本类型，取自已安装的脚本类型\n"
            "- verify_script：验证脚本代码，把检查到的实际情况通过 stdout 输出\n"
            "- timeout：验证脚本最长执行秒数，整数，超时即终止\n\n"
            f"完成标准：{self._plan['completion']}\n\n"
            f"任务脚本：\n{step.script}\n\n"
            f"任务脚本的输出：\n{step.output}"
        )
        logger.info("[%s][d=%s] 请求 LLM 编写验证脚本", self.title, self.deepth)
        self.flow_send_request(payload, include_llm_history=False)

    # 验证脚本回包：运行验证脚本，记录它的实际运行结果，随后请求判断是否达成。
    def receive_verify_script(self, data: dict) -> bool:
        if not isinstance(data, dict):
            data = {}
        step = self._script.get_last_step()
        type_value = data.get("script_type")
        type_value = type_value.value if isinstance(type_value, AEScriptType) else type_value
        script = str(data.get("verify_script", "") or "").strip()
        if type_value not in self.VALID_TYPES or not script:
            step.apply_verify_script("")
            step.apply_verify_output("", "LLM 未返回可运行的验证脚本")
            self._request_verify_judgement()
            return True
        step.apply_verify_script(script)
        try:
            captured = self._script.run_verify_script(type_value, script, self._parse_timeout(data.get("timeout")))
        except Exception as e:
            step.apply_verify_output("", f"验证脚本无法运行：{e}")
        else:
            error = "" if captured["returncode"] == 0 else f"退出码 {captured['returncode']}"
            step.apply_verify_output(AEScript.merge_output(captured["stdout"], captured["stderr"]), error)
        logger.info("[%s][d=%s] 验证脚本运行结束，%s", self.title, self.deepth, step.verification.replace("\n", "；")[:200])
        self._request_verify_judgement()
        return True

    # 验证结论：请求 LLM 按完成标准，对照验证脚本的实际运行结果判断是否达成。
    def _request_verify_judgement(self) -> None:
        out_schema = self.generateFlowOutput(AERoleExecuteFunction.receive_script_verify, {
            "passed": llm_placeholder(AELLMDataType.boolean),
            "reason": llm_placeholder(AELLMDataType.string),
        })
        payload = AELLMPayload(out_schema=out_schema, deepth=self.deepth, temperature=0.3)
        step = self._script.get_last_step()
        payload.add_user_message(
            "根据完成标准，判断任务的实际结果是否达成【当前任务】。\n"
            "必须填写以下两个字段，缺一不可：\n"
            "- passed：是否完全达成，true 或 false；有任何未达成的部分，或实际情况无法确认，即为 false\n"
            "- reason：未达成的原因；达成时写「无」\n"
            "判断依据：以验证脚本的实际运行结果为准，任务脚本打印的内容仅作参考。\n\n"
            f"完成标准：{self._plan['completion']}\n\n"
            f"验证脚本的运行结果：\n{step.verification}\n\n"
            f"验证脚本：\n{step.verify_script or '无'}\n\n"
            f"任务脚本的输出：\n{step.output}"
        )
        logger.info("[%s][d=%s] 请求 LLM 判断任务是否达成", self.title, self.deepth)
        self.flow_send_request(payload, include_llm_history=False)

    # 验证结论回包：达成则总结；未达成且未达上限则修正重试；达上限则以失败结束并说明原因。
    def receive_script_verify(self, data: dict) -> bool:
        step = self._script.get_last_step()
        if not step.apply_verify_result(data if isinstance(data, dict) else {}):
            self.flow_complete("生成 '验证结论'，llm 未返回", AEFlowCompleteResult.error)
            return True
        if step.passed:
            self._summarize_step_result()
        elif self._script.get_attempts() >= self.MAX_ATTEMPTS:
            failure = f"脚本执行 {self._script.get_attempts()} 次，均未达成完成标准。"
            if step.reason:
                failure += f"\n未达成的原因：{step.reason}"
            self.flow_complete(failure, AEFlowCompleteResult.error)
        else:
            self._request_generate()
        return True

    # ==================== 总结执行结果 ====================

    # 验证达成后请求 LLM 汇总脚本执行结论，结论以验证脚本的实际运行结果为准。
    def _summarize_step_result(self) -> None:
        out_schema = self.generateFlowOutput(AERoleExecuteFunction.receive_summary)
        payload = AELLMPayload(out_schema=out_schema, deepth=self.deepth, temperature=0.7)
        step = self._script.get_last_step()
        payload.add_user_message(
            "根据【当前任务】整理成易于理解的结论，结论以验证脚本的实际运行结果为准。\n"
            "填写内容：结论性表述，准确连贯；结果数据如实照搬，不脱敏、不篡改、不重写，完整、无丢失。\n\n"
            f"验证脚本的运行结果：\n{step.verification}\n\n"
            f"任务脚本的输出：\n{step.output}"
        )
        self.flow_send_request(payload)

    # 脚本执行结论回包：取文本直接完成 flow。
    def receive_summary(self, data: dict) -> bool:
        self.flow_complete(str(data or "").strip())
        return True
