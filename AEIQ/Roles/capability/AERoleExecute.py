"""AERoleExecute - 脚本执行能力 mixin。

LLM 自主决策脚本执行流程（选型/生成/验证/修正/完成），看上下文选下一步；
各步骤的具体操作（选 type/生成 script/评分 score）由对应步骤的独立 LLM 请求完成。
执行（_run_script）由程序在 generate 后自动触发，结果回填到当前 attempt 供 LLM 下轮决策。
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


class AEScriptType(str, Enum):
    """脚本类型常量枚举"""
    python = "python"
    shell = "shell"
    ruby = "ruby"


class AEScriptStep(str, Enum):
    """脚本执行子动作（LLM 自主决策的步骤）。"""
    detect_env = "detect_env"    # 探测环境（系统/脚本类型/已装工具）
    select_type = "select_type"  # 选脚本类型（python/shell/ruby）
    generate = "generate"        # 生成或修正脚本
    verify = "verify"            # 验证执行结果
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
    执行（_run_script）由程序在 generate 后自动触发，结果回填到当前 attempt 供 LLM 下轮决策。

    流程：do_execute → _orchestrate_script（决策 step）→ receive_script_step →
    各 _request_xxx（独立 LLM 请求）→ 各回包 → generate 后 _run_script → _orchestrate_script
    循环至 LLM 选 complete 或达 MAX_ATTEMPTS。
    """

    VALID_TYPES = tuple(t.value for t in AEScriptType)
    PASS_SCORE = 80
    MAX_ATTEMPTS = 5

    STEP_DESCRIPTIONS = {
        AEScriptStep.detect_env: "探测当前环境（系统/脚本/工具）",
        AEScriptStep.select_type: "选脚本类型",
        AEScriptStep.generate: "生成或修正脚本",
        AEScriptStep.verify: "验证执行结果",
        AEScriptStep.complete: "完成（验证通过或无法继续）",
    }

    type: str = ""
    env_info: str = ""
    env_detected: bool = False

    # ==================== 决策循环（只选 step + reason） ====================

    # 流程入口：初始化记账后进入 LLM 决策循环。
    def do_execute(self, action_result: ActionResult) -> None:
        self.attempts = []
        self.type = ""
        self.env_info = ""
        self.env_detected = False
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
        available_steps = " / ".join(
            s.value for s in AEScriptStep
            if not (s == AEScriptStep.detect_env and self.env_detected)
        )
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
        context_parts.append(f"脚本类型：{self.type or '未选定'}")
        if self.env_info:
            context_parts.append(f"环境信息：\n{self.env_info}")
        if self.attempts:
            history = "\n".join(att.to_history_message(i) for i, att in enumerate(self.attempts))
            context_parts.append(f"历次执行记录：\n{history}")
        messages.append({AE_ROLE: AEConentRole.SYSTEM.value, AE_CONTENT: "\n".join(context_parts)})
        # USER: 子动作清单 + 指令
        available = {s: d for s, d in self.STEP_DESCRIPTIONS.items()
                     if not (s == AEScriptStep.detect_env and self.env_detected)}
        step_list = "\n".join(f"- {s.value}：{desc}" for s, desc in available.items())
        messages.append({
            AE_ROLE: AEConentRole.USER.value,
            AE_CONTENT: f"依据上下文，选择下一步。\n{step_list}",
        })
        return messages

    # 决策回包：解析 step，触发对应步骤的独立 LLM 请求。
    def receive_script_step(self, data: dict) -> bool:
        if not isinstance(data, dict):
            data = {}
        step_str = str(data.get("step", "") or "").strip()
        try:
            step = AEScriptStep(step_str)
        except ValueError:
            logger.warning("[%s][d=%s] 未识别的脚本步骤 %s，重新决策", self.title, self.deepth, step_str)
            self._orchestrate_script()
            return True
        logger.info("[%s][d=%s] 脚本执行决策: step=%s", self.title, self.deepth, step.value)
        if step == AEScriptStep.detect_env:
            if self.env_detected:
                logger.warning("[%s][d=%s] detect_env 已执行，跳过重新决策", self.title, self.deepth)
                self._orchestrate_script()
            else:
                self._detect_env()
        elif step == AEScriptStep.select_type:
            self._request_select_type()
        elif step == AEScriptStep.generate:
            self._request_generate()
        elif step == AEScriptStep.verify:
            self._request_verify()
        elif step == AEScriptStep.complete:
            self._complete()
        return True

    # 探测环境：程序跑探测命令获取系统/脚本/工具信息，结果存 env_info 供决策参考。
    def _detect_env(self) -> None:
        import subprocess
        import platform
        import shutil
        parts = [f"OS: {platform.system()} {platform.release()} ({platform.machine()})"]
        for name in ["python", "ruby", "zsh"]:
            path = shutil.which(name)
            if not path:
                parts.append(f"{name}: 未安装")
                continue
            version = ""
            try:
                result = subprocess.run([name, "--version"], capture_output=True, text=True, timeout=5)
                version = (result.stdout or result.stderr).strip()
            except Exception:
                pass
            parts.append(f"{name} {version} ({path})")
            pkg_cmd = {"python": ["pip", "list", "--format=freeze"], "ruby": ["gem", "list"]}.get(name)
            if pkg_cmd and shutil.which(pkg_cmd[0]):
                try:
                    result = subprocess.run(pkg_cmd, capture_output=True, text=True, timeout=15)
                    if result.returncode == 0:
                        libs = [l.strip() for l in result.stdout.strip().splitlines() if l.strip()]
                        parts.append(f"  已装库({len(libs)}): {', '.join(libs[:30])}")
                except Exception:
                    pass
        self.env_info = "\n".join(parts)
        self.env_detected = True
        logger.info("[%s][d=%s] 环境探测完成", self.title, self.deepth)
        self._orchestrate_script()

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

    # 生成：请求 LLM 生成或修正脚本（有历次记录则据此修正）。
    def _request_generate(self) -> None:
        from Context.Context.AELLMPayload import AELLMPayload, llm_generate
        from Roles.RoleBase.AERoleType import AEConentRole, AE_ROLE
        target = self.input.get_target() if self.input is not None else ""
        system_content = f"目标：{target}\n脚本类型：{self.type}"
        if self.attempts:
            history = "\n".join(att.to_history_message(i) for i, att in enumerate(self.attempts))
            system_content += f"\n历次执行记录（脚本/结果/验证）：\n{history}"
        messages = [
            {AE_ROLE: AEConentRole.SYSTEM.value, AE_CONTENT: system_content},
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
        gen_temp = min(0.2 + len(self.attempts) * 0.2, 0.8)
        payload = AELLMPayload(messages=messages, out_schema=flow_out.out_schema, temperature=gen_temp)
        logger.info("[%s][d=%s] 请求 LLM 生成 %s 脚本（temperature=%.1f）", self.title, self.deepth, self.type, gen_temp)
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
