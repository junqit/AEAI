"""AEScriptStep - 单次脚本执行步骤的包装。

承载一次 generate→run→verify 周期的完整信息：任务脚本及其执行结果、验证脚本及其实际运行结果、验证结论与原因。
验证脚本由 LLM 按完成标准编写，用来检查任务的实际结果。
"""
from dataclasses import dataclass

# 验证结论中表示达成与未达成的文字写法
_PASSED_WORDS = ("true", "yes", "y", "1", "是", "达成")
_FAILED_WORDS = ("false", "no", "n", "0", "否", "未达成")


@dataclass
class AEScriptStep:
    """单次脚本执行步骤：任务脚本与执行结果 + 验证脚本与运行结果 + 验证结论与原因。"""

    _script: str = ""
    _stdout: str = ""
    _error: str = ""
    _verify_script: str = ""
    _verify_output: str = ""
    _verify_error: str = ""
    _passed: bool = False
    _reason: str = ""

    def __init__(self, script: str = "", stdout: str = "", error: str = ""):
        self._script = script
        self._stdout = stdout
        self._error = error
        self._verify_script = ""
        self._verify_output = ""
        self._verify_error = ""
        self._passed = False
        self._reason = ""

    @property
    def script(self) -> str:
        return self._script

    @script.setter
    def script(self, value: str) -> None:
        self._script = value

    @property
    def stdout(self) -> str:
        return self._stdout

    @stdout.setter
    def stdout(self, value: str) -> None:
        self._stdout = value

    @property
    def error(self) -> str:
        return self._error

    @error.setter
    def error(self, value: str) -> None:
        self._error = value

    @property
    def reason(self) -> str:
        return self._reason

    @reason.setter
    def reason(self, value: str) -> None:
        self._reason = value

    @property
    def output(self) -> str:
        """执行结果：有 error 时为 error 与程序输出，否则为 stdout。"""
        if self._error and self._stdout:
            return f"{self._error}\n程序输出：\n{self._stdout}"
        return self._error or self._stdout

    @property
    def verify_script(self) -> str:
        return self._verify_script

    # 记录 LLM 为本次执行编写的验证脚本
    def apply_verify_script(self, script: str) -> None:
        self._verify_script = script

    # 记录验证脚本的实际运行结果；运行出错时 error 为错误原因
    def apply_verify_output(self, output: str, error: str = "") -> None:
        self._verify_output = output or ""
        self._verify_error = error or ""

    # 验证脚本的实际运行结果，即判断任务是否达成所依据的实际结果
    @property
    def verification(self) -> str:
        if self._verify_error:
            text = f"验证脚本运行出错：{self._verify_error}"
            if self._verify_output:
                text += f"\n程序输出：\n{self._verify_output}"
            return text
        if not self._verify_script:
            return "验证脚本尚未运行"
        return self._verify_output or "验证脚本没有输出任何内容"

    @property
    def passed(self) -> bool:
        """验证是否达成。"""
        return self._passed

    # 解析验证结论回包，一次性设置是否达成与原因；passed 缺失或无法识别返回 False
    def apply_verify_result(self, data: dict) -> bool:
        """从验证结论回包 data 解析是否达成与原因，一次性写入；passed 缺失或无法识别返回 False。"""
        if not isinstance(data, dict):
            data = {}
        verdict = data.get("passed")
        if isinstance(verdict, bool):
            passed = verdict
        elif isinstance(verdict, str) and verdict.strip().lower() in _PASSED_WORDS:
            passed = True
        elif isinstance(verdict, str) and verdict.strip().lower() in _FAILED_WORDS:
            passed = False
        else:
            return False
        self._passed = passed
        verify_reason = str(data.get("reason", "") or "").strip()
        if verify_reason:
            self._reason = (self._reason + ("；" if self._reason else "") + verify_reason).strip()
        return True

    def to_prompt(self) -> str:
        """返回整个 step 的描述信息：脚本、验证脚本的运行结果、执行结果、验证结论、原因。"""
        parts = []
        if self._script:
            parts.append(f"脚本：\n{self._script}")
        parts.append(f"验证脚本的运行结果：\n{self.verification}")
        if self.output:
            parts.append(f"执行结果：\n{self.output}")
        parts.append(f"验证结论：{'达成' if self._passed else '未达成'}")
        if self._reason:
            parts.append(f"原因：{self._reason}")
        return "\n\n".join(parts)
