"""AERoleExecute - 脚本执行能力 mixin。

固定流程：探测环境 → 选脚本类型 → 生成脚本 → 执行 → 验证 → 通过则完成，不通过则回到生成修正。
各步骤的具体操作（选 type/生成 script/评分 score）由对应步骤的独立 LLM 请求完成。
执行（_run_script）由程序在 generate 后自动触发，验证通过后直接完成。
"""
import logging
import re
from enum import Enum

from WorkFlows.FlowWork.AEFlowDelegate import AEFlowCompletEvent
from WorkFlows.FlowWork.AEFlowInfo import AE_IDENT, AE_CONTENT
from Tools.Excutor.AERuntimeExcutor import AEFunctional
from Roles.RoleBase.AERole import AERole
from WorkFlows.FlowWork.AEFlowContext import ActionResult

logger = logging.getLogger(__name__)


class AERoleExecuteFunction(AEFunctional):
    """AERoleExecute 专属回包功能性方法名。"""
    receive_select_type = "receive_select_type"          # 选型回包（type）
    receive_generate = "receive_generate"                # 生成回包（script）
    receive_script_verify = "receive_script_verify"  # 脚本验证回包（score + reason）


class AEScriptType(str, Enum):
    """脚本类型常量枚举"""
    python = "python"
    shell = "shell"
    ruby = "ruby"


class AERoleExecute(AERole):
    """脚本执行能力 mixin：固定流程执行脚本（探测→选型→生成→执行→验证→完成/修正）。

    流程：do_execute → _detect_env → _request_select_type → receive_select_type →
    _request_generate → receive_generate → _run_script → _request_verify →
    receive_script_verify → 通过则 _complete，不通过则 _request_generate（修正）。
    """

    VALID_TYPES = tuple(t.value for t in AEScriptType)
    PASS_SCORE = 80

    type: str = ""
    env_info: str = ""
    env_detected: bool = False
    # 当前执行结果
    _stdout: str = ""
    _error: str = ""
    _attempts: int = 0
    _verify_reason: str = ""
    _last_script: str = ""
    _last_score: int = 0

    # ==================== 流程入口 ====================

    # 流程入口：初始化后探测环境。
    def do_execute(self, action_result: ActionResult) -> None:
        self.type = ""
        self.env_info = ""
        self.env_detected = False
        self._stdout = ""
        self._error = ""
        self._detect_env()

    # 探测环境：程序跑探测命令获取系统/脚本/工具信息，结果存 env_info，完成后选脚本类型。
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

    # 生成：请求 LLM 生成或修正脚本（重试时带上次失败原因 + 程序输出）。
    def _request_generate(self) -> None:
        from Context.Context.AELLMPayload import AELLMPayload, llm_generate
        out_schema = self.generateFlowOutput(AERoleExecuteFunction.receive_generate, {"script": llm_generate("可执行的脚本文本")})
        payload = AELLMPayload(out_schema=out_schema, deepth=self.deepth, temperature=0.4)
        user_msg = (
            f"请用 {self.type} 编写一个可独立执行的脚本，使其执行后在 stdout 产出目标结果。"
            "严格按以下结构输出，含：\n  - script：纯代码\n\n"
            "要求：\n"
            "- 切实解决目标，不得拒绝或用占位符绕过\n"
            "- 不得捏造数据，所需数据须真实获取或计算\n"
            "- 可无人值守执行，禁止交互输入，参数硬编码或环境变量\n"
            "- stdout 只输出最终结果"
        )
        if self._attempts > 0:
            last_output = self._error if self._error else self._stdout
            user_msg += (
                f"\n\n—— 第 {self._attempts} 次尝试未通过验证，请修正脚本 ——\n"
                f"上次脚本：\n{self._last_script}\n"
                f"上次程序输出：\n{last_output}\n"
                f"验证结果：score={self._last_score}，原因：{self._verify_reason}"
            )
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
            "请根据当前目标，评判程序输出是否达成当前目标，含以下字段：\n"
            "  - score：0 到 100 的整数分值（100 为完全符合）\n"
            "  - reason：若不达标，给出原因；达标则留空\n"
            "须通读全部程序输出综合判断，不得只看开头即下结论。"
        )
        logger.info("[%s][d=%s] 请求 LLM 验证脚本执行结果", self.title, self.deepth)
        self.flow_send_request(payload)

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
        self._last_script = script
        self._run_script(script)
        return True

    # 脚本验证回包：通过则直接完成，不通过则回到生成修正（与 AERoleVerify.receive_verify 区分命名）
    def receive_script_verify(self, data: dict) -> bool:
        if not isinstance(data, dict):
            data = {}
        score = self._parse_score(data.get("score"))
        logger.info("[%s][d=%s] 脚本验证: score=%d", self.title, self.deepth, score)
        if score >= self.PASS_SCORE:
            self._complete()
        else:
            self._verify_reason = str(data.get("reason", "") or "").strip()
            self._last_score = score
            self._attempts += 1
            self._request_generate()
        return True

    # ==================== 执行与完成 ====================

    # 执行脚本；结果回填后请求验证。
    def _run_script(self, script: str) -> None:
        from Tools.Scrips.AEScriptRunner import get_runner
        self._stdout = ""
        self._error = ""
        try:
            runner = get_runner(self.type)
            self._stdout = runner.run(script)
            logger.info("[%s][d=%s] 脚本执行成功(type=%s)", self.title, self.deepth, self.type)
        except Exception as e:
            self._error = str(e)
            logger.error("[%s][d=%s] 脚本执行失败(type=%s): %s", self.title, self.deepth, self.type, self._error)
        # script + 执行结果作为一次完整 LLM response 记入 flowContext.llm_history（验证方经历史上下文可见）
        output = self._error if self._error else self._stdout
        self.flow_context.record_llm_response(f"{script}\n程序输出：\n{output}")
        self._request_verify()

    # 以执行结果完成本 flow。
    def _complete(self) -> None:
        results = self._stdout if self._stdout else ""
        if not results:
            logger.warning("[%s][d=%s] 脚本未通过验证，以错误完成", self.title, self.deepth)
            self.flow_complete("脚本执行未通过验证", AEFlowCompletEvent.error)
            return
        self.flow_complete(results)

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
