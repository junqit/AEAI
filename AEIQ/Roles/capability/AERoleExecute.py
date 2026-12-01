"""AERoleExecute - 脚本执行能力 mixin。

LLM 自主决策脚本执行流程（选型/生成/验证/修正/完成），看上下文选下一步；
各步骤的具体操作（选 type/生成 script/评分 score）由对应步骤的独立 LLM 请求完成。
执行（_run_script）由程序在 generate/fix 后自动触发，结果回填到当前 attempt 供 LLM 下轮决策。
"""
import logging
import re
from dataclasses import dataclass
from enum import Enum
from typing import Optional

from WorkFlows.FlowWork.AEFlowDelegate import AEFlowCompletEvent
from WorkFlows.FlowWork.AEFlowInfo import AE_IDENT, AE_CONTENT
from Tools.Excutor.AERuntimeExcutor import AEFunctional
from Roles.RoleBase.AERole import AERole
from Roles.RoleBase.AEFlowContext import ActionResult

logger = logging.getLogger(__name__)


class AERoleExecuteFunction(AEFunctional):
    """AERoleExecute 专属回包功能性方法名。"""
    receive_script_step = "receive_script_step"          # LLM 决策下一步（step + reason）
    receive_select_type = "receive_select_type"          # 选型回包（type）
    receive_generate = "receive_generate"                # 生成回包（script）
    receive_verify = "receive_verify"                    # 验证回包（score + reason）
    receive_fix = "receive_fix"                          # 修正回包（script）


class AEScriptType(str, Enum):
    """脚本类型常量枚举"""
    python = "python"
    shell = "shell"
    ruby = "ruby"


class AEScriptStep(str, Enum):
    """脚本执行子动作（LLM 自主决策的步骤）。"""
    select_type = "select_type"  # 选脚本类型（python/shell/ruby）
    generate = "generate"        # 生成脚本
    verify = "verify"            # 验证执行结果
    fix = "fix"                  # 修正脚本
    complete = "complete"        # 完成（验证通过或无法继续）


@dataclass
class AEScriptAttempt:
    """单次执行记账：脚本内容 + 执行结果 + 验证评分（含理由）。

    stdout 与 error 互斥：执行成功记 stdout（error 空）；执行失败记 error（stdout 空）。
    score/reason 仅在 LLM 验证后由 apply_verify_result 回填到该次 attempt。
    """
    script: str = ""
    stdout: str = ""
    error: str = ""
    score: Optional[int] = None
    reason: str = ""

    # 拼装本 attempt 供 LLM 决策参考的消息块（含脚本/执行结果/验证评分）
    def to_history_message(self, index: int) -> str:
        lines = [f"—— 第 {index + 1} 次 ——", f"脚本内容:\n{self.script}"]
        if self.error:
            lines.append(f"执行结果: 执行失败 → {self.error}")
        else:
            lines.append(f"程序输出:\n{self.stdout}")
        if self.score is not None:
            lines.append(f"评分: {self.score}/100；不达标理由: {self.reason}")
        return "\n".join(lines)

    # 解析 LLM 验证回包（score + reason）并回填到本 attempt
    def apply_verify_result(self, data: dict) -> None:
        if not isinstance(data, dict):
            data = {}
        self.score = self._parse_score(data.get("score"))
        self.reason = str(data.get("reason", "") or "")

    # 容错解析 0-100 整数分值；失败返回 0
    @staticmethod
    def _parse_score(value) -> int:
        if isinstance(value, bool):
            return 0
        if isinstance(value, (int, float)):
            n = int(value)
        elif isinstance(value, str):
            m = re.search(r"\d+", value)
            n = int(m.group()) if m else 0
        else:
            n = 0
        return max(0, min(100, n))


class AERoleExecute(AERole):
    """脚本执行能力 mixin：LLM 自主决策脚本执行流程（选型/生成/验证/修正/完成）。

    决策循环只选 step + reason（各步骤操作不同，不在决策回包混合）；
    选定 step 后由对应步骤的独立 LLM 请求完成操作（选 type/生成 script/评分 score/修正 script）。
    执行（_run_script）由程序在 generate/fix 后自动触发，结果回填到当前 attempt 供 LLM 下轮决策。

    流程：do_execute → _orchestrate_script（决策 step）→ receive_script_step →
    各 _request_xxx（独立 LLM 请求）→ 各回包 → generate/fix 后 _run_script → _orchestrate_script
    循环至 LLM 选 complete 或达 MAX_ATTEMPTS。
    """

    VALID_TYPES = tuple(t.value for t in AEScriptType)
    PASS_SCORE = 80
    MAX_ATTEMPTS = 5

    type: str = ""

    # ==================== 决策循环（只选 step + reason） ====================

    # 流程入口：初始化记账后进入 LLM 决策循环。
    def do_execute(self, action_result: ActionResult) -> None:
        self.attempts = []
        self.type = ""
        self._orchestrate_script()

    # LLM 决策：看上下文选下一步（step + reason）；达上限强制完成。
    def _orchestrate_script(self) -> None:
        from Context.Context.AELLMPayload import AELLMPayload, llm_generate
        if len(self.attempts) >= self.MAX_ATTEMPTS:
            logger.warning("[%s][d=%s] 脚本尝试达上限 %d，强制完成", self.title, self.deepth, self.MAX_ATTEMPTS)
            self._complete()
            return
        messages = self._build_script_decision_messages()
        flow_out = self.generateFlowOutput(AERoleExecuteFunction.receive_script_step)
        available_steps = " / ".join(s.value for s in AEScriptStep)
        flow_out.set_llm_out({
            "step": llm_generate(f"下一步：{available_steps}"),
            "reason": llm_generate("选择该步骤的原因"),
        })
        payload = AELLMPayload(messages=messages, out_schema=flow_out.out_schema, temperature=0.3)
        logger.info("[%s][d=%s] 请求 LLM 决策脚本执行下一步", self.title, self.deepth)
        self.flow_send_llm_request(payload)

    # 构建决策消息：角色身份 + 脚本执行上下文（目标/类型/历次）+ 子动作清单 + 指令。
    def _build_script_decision_messages(self) -> list:
        from Roles.RoleBase.AERoleType import AEConentRole, AE_ROLE
        messages = []
        # SYSTEM: 角色身份
        system_parts = []
        if self.title:
            system_parts.append(f"身份：{self.title}")
        if self.responsibility:
            system_parts.append(f"能力范围：{self.responsibility}")
        if system_parts:
            messages.append({AE_ROLE: AEConentRole.SYSTEM.value, AE_CONTENT: "".join(system_parts)})
        # SYSTEM: 脚本执行上下文（目标 + 已选类型 + 历次执行记录）
        target = self.input.get_target() if self.input is not None else ""
        context_parts = [f"目标：{target}"]
        if self.type:
            context_parts.append(f"脚本类型：{self.type}")
        if self.attempts:
            history = "\n".join(att.to_history_message(i) for i, att in enumerate(self.attempts))
            context_parts.append(f"历次执行记录：\n{history}")
        messages.append({AE_ROLE: AEConentRole.SYSTEM.value, AE_CONTENT: "\n".join(context_parts)})
        # USER: 子动作清单 + 指令
        available_steps = " / ".join(s.value for s in AEScriptStep)
        messages.append({
            AE_ROLE: AEConentRole.USER.value,
            AE_CONTENT: (
                f"依据上下文与环境，选择下一步（{available_steps}）。\n"
                "- select_type：选脚本类型\n"
                "- generate：生成脚本\n"
                "- verify：验证执行结果\n"
                "- fix：修正脚本\n"
                "- complete：完成（验证通过或无法继续）"
            ),
        })
        return messages

    # 决策回包：解析 step，触发对应步骤的独立 LLM 请求。
    def receive_script_step(self, data: dict) -> bool:
        if not isinstance(data, dict):
            data = {}
        step = str(data.get("step", "") or "").strip()
        logger.info("[%s][d=%s] 脚本执行决策: step=%s", self.title, self.deepth, step)
        if step == AEScriptStep.select_type.value:
            self._request_select_type()
        elif step == AEScriptStep.generate.value:
            self._request_generate()
        elif step == AEScriptStep.verify.value:
            self._request_verify()
        elif step == AEScriptStep.fix.value:
            self._request_fix()
        elif step == AEScriptStep.complete.value:
            self._complete()
        else:
            logger.warning("[%s][d=%s] 未识别的脚本步骤 %s，重新决策", self.title, self.deepth, step)
            self._orchestrate_script()
        return True

    # ==================== 各步骤独立 LLM 请求 ====================

    # 选型：请求 LLM 选脚本类型（python/shell/ruby）。
    def _request_select_type(self) -> None:
        from Context.Context.AELLMPayload import AELLMPayload, llm_generate
        from Roles.RoleBase.AERoleType import AEConentRole, AE_ROLE
        target = self.input.get_target() if self.input is not None else ""
        messages = [
            {AE_ROLE: AEConentRole.SYSTEM.value, AE_CONTENT: f"目标：{target}"},
            {AE_ROLE: AEConentRole.USER.value, AE_CONTENT: (
                "请根据目标与环境，选择最匹配的脚本类型，输出 JSON，含：\n"
                "  - type：在 python / shell / ruby 中选择匹配的一种\n"
                "  - reason：简短说明为何该类型匹配"
            )},
        ]
        flow_out = self.generateFlowOutput(AERoleExecuteFunction.receive_select_type)
        flow_out.set_llm_out({
            "type": llm_generate("python / shell / ruby 之一"),
            "reason": llm_generate("简短理由"),
        })
        payload = AELLMPayload(messages=messages, out_schema=flow_out.out_schema, temperature=0.3)
        logger.info("[%s][d=%s] 请求 LLM 选脚本类型", self.title, self.deepth)
        self.flow_send_llm_request(payload)

    # 生成：请求 LLM 生成脚本内容。
    def _request_generate(self) -> None:
        from Context.Context.AELLMPayload import AELLMPayload, llm_generate
        from Roles.RoleBase.AERoleType import AEConentRole, AE_ROLE
        target = self.input.get_target() if self.input is not None else ""
        messages = [
            {AE_ROLE: AEConentRole.SYSTEM.value, AE_CONTENT: f"目标：{target}\n脚本类型：{self.type}"},
            {AE_ROLE: AEConentRole.USER.value, AE_CONTENT: (
                f"请用 {self.type} 编写一个可独立执行的脚本，使其执行后在 stdout 产出目标结果。"
                "严格输出 JSON，含：\n  - script：纯代码\n\n"
                "要求：\n"
                "- 切实解决目标，不得拒绝或用占位符绕过\n"
                "- 不得捏造数据，所需数据须真实获取或计算\n"
                "- 可无人值守执行，禁止交互输入，参数硬编码或环境变量\n"
                "- stdout 只输出最终结果"
            )},
        ]
        flow_out = self.generateFlowOutput(AERoleExecuteFunction.receive_generate)
        flow_out.set_llm_out({"script": llm_generate("可执行的脚本文本")})
        payload = AELLMPayload(messages=messages, out_schema=flow_out.out_schema, temperature=0.2)
        logger.info("[%s][d=%s] 请求 LLM 生成 %s 脚本", self.title, self.deepth, self.type)
        self.flow_send_llm_request(payload)

    # 验证：请求 LLM 评判执行结果（0-100）。
    def _request_verify(self) -> None:
        from Context.Context.AELLMPayload import AELLMPayload, llm_generate
        from Roles.RoleBase.AERoleType import AEConentRole, AE_ROLE
        if not self.attempts:
            self._orchestrate_script()
            return
        att = self.attempts[-1]
        stdout = att.error if att.error else att.stdout
        messages = [
            {AE_ROLE: AEConentRole.SYSTEM.value, AE_CONTENT: (
                f"目标：{self.input.get_target() or ''}\n程序输出：\n{stdout}"
            )},
            {AE_ROLE: AEConentRole.USER.value, AE_CONTENT: (
                "请根据目标，评判程序输出是否达成目标，输出 JSON，含：\n"
                "  - score：0 到 100 的整数分值（100 为完全符合）\n"
                "  - reason：若不达标，给出原因；达标则留空\n"
                "须通读全部程序输出综合判断，不得只看开头即下结论。"
            )},
        ]
        flow_out = self.generateFlowOutput(AERoleExecuteFunction.receive_verify)
        flow_out.set_llm_out({
            "score": llm_generate("0-100 整数分值"),
            "reason": llm_generate("不达标原因；达标留空"),
        })
        payload = AELLMPayload(messages=messages, out_schema=flow_out.out_schema, temperature=0.3)
        logger.info("[%s][d=%s] 请求 LLM 验证脚本执行结果", self.title, self.deepth)
        self.flow_send_llm_request(payload)

    # 修正：请求 LLM 依据历次记录修正脚本。
    def _request_fix(self) -> None:
        from Context.Context.AELLMPayload import AELLMPayload, llm_generate
        from Roles.RoleBase.AERoleType import AEConentRole, AE_ROLE
        history = "\n".join(att.to_history_message(i) for i, att in enumerate(self.attempts))
        messages = [
            {AE_ROLE: AEConentRole.SYSTEM.value, AE_CONTENT: (
                f"脚本类型：{self.type}\n目标：{self.input.get_target() or ''}\n"
                f"历次执行记录（脚本/结果/验证）：\n{history}"
            )},
            {AE_ROLE: AEConentRole.USER.value, AE_CONTENT: (
                "请依据目标与历次执行记录修正脚本，使其执行后在 stdout 产出目标结果。"
                "严格输出 JSON，含：\n  - script：修正后的完整脚本内容（仅脚本代码本身）"
            )},
        ]
        flow_out = self.generateFlowOutput(AERoleExecuteFunction.receive_fix)
        flow_out.set_llm_out({"script": llm_generate("修正后的完整脚本内容")})
        fix_temp = min(0.2 + len(self.attempts) * 0.2, 0.8)
        payload = AELLMPayload(messages=messages, out_schema=flow_out.out_schema, temperature=fix_temp)
        logger.info("[%s][d=%s] 请求 LLM 修正脚本（temperature=%.1f）", self.title, self.deepth, fix_temp)
        self.flow_send_llm_request(payload)

    # ==================== 各步骤回包 ====================

    # 选型回包：存 type 后回决策循环。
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
        self._orchestrate_script()
        return True

    # 生成回包：创建 attempt 后执行脚本。
    def receive_generate(self, data: dict) -> bool:
        script = data.get("script") if isinstance(data, dict) else None
        if script is None and isinstance(data, str):
            script = data
        script = (script or "").strip()
        if not script:
            logger.warning("[%s][d=%s] 生成脚本为空，重新决策", self.title, self.deepth)
            self._orchestrate_script()
            return True
        self.attempts.append(AEScriptAttempt(script=script))
        self._run_script()
        return True

    # 验证回包：存 score/reason 后回决策循环。
    def receive_verify(self, data: dict) -> bool:
        if not self.attempts:
            logger.warning("[%s][d=%s] verify 无当前 attempt，重新决策", self.title, self.deepth)
            self._orchestrate_script()
            return True
        att = self.attempts[-1]
        att.apply_verify_result(data)
        logger.info("[%s][d=%s] 脚本验证: score=%d", self.title, self.deepth, att.score)
        self._orchestrate_script()
        return True

    # 修正回包：创建新 attempt 后执行脚本。
    def receive_fix(self, data: dict) -> bool:
        fixed = data.get("script") if isinstance(data, dict) else None
        if fixed is None and isinstance(data, str):
            fixed = data
        fixed = (fixed or "").strip()
        self.attempts.append(AEScriptAttempt(script=fixed))
        logger.info("[%s][d=%s] 收到修正脚本，重新执行", self.title, self.deepth)
        self._run_script()
        return True

    # ==================== 执行与完成 ====================

    # 执行当前 attempt 脚本；结果回填后由 LLM 决策下一步（验证/修正/完成）。
    def _run_script(self) -> None:
        from Tools.Scrips.AEScriptRunner import get_runner
        att = self.attempts[-1]
        try:
            runner = get_runner(self.type)
            stdout = runner.run(att.script)
            att.stdout = stdout
            logger.info("[%s][d=%s] 脚本执行成功(type=%s)", self.title, self.deepth, self.type)
        except Exception as e:
            att.error = str(e)
            logger.error("[%s][d=%s] 脚本执行失败(type=%s): %s", self.title, self.deepth, self.type, att.error)
        self._orchestrate_script()

    # 组装出站结果：验证通过的成功 stdout。
    def _build_results(self) -> str:
        out = []
        for att in self.attempts:
            if att.score is not None and att.score >= self.PASS_SCORE:
                out.append(att.stdout)
        return "\n".join(out)

    # 以执行结果完成本 flow。
    def _complete(self) -> None:
        results = self._build_results()
        if not results:
            logger.warning("[%s][d=%s] 脚本未通过验证，以错误完成", self.title, self.deepth)
            self.flow_complete(
                {AE_IDENT: self.delegate.ident if self.delegate is not None else self.ident,
                 AE_CONTENT: "脚本执行未通过验证"},
                AEFlowCompletEvent.error,
            )
            return
        delegate_ident = self.delegate.ident if self.delegate is not None else self.ident
        self.flow_complete({AE_IDENT: delegate_ident, AE_CONTENT: results})
