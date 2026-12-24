"""AEScriptStep - 单次脚本执行步骤的包装。

承载一次 generate→run→verify 周期的完整信息：脚本、执行结果、验证分数与原因。
"""
import re
from dataclasses import dataclass


@dataclass
class AEScriptStep:
    """单次脚本执行步骤：脚本 + 结果 + 分数 + 原因。"""

    _script: str = ""
    _stdout: str = ""
    _error: str = ""
    _score: int = 0
    _reason: str = ""

    # 验证通过分数门槛（> PASS_SCORE 为成功）
    PASS_SCORE = 90

    def __init__(self, script: str = "", stdout: str = "", error: str = "",
                 score: int = 0, reason: str = ""):
        self._script = script
        self._stdout = stdout
        self._error = error
        self._score = score
        self._reason = reason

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
    def score(self) -> int:
        return self._score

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
    def passed(self) -> bool:
        """是否通过验证。"""
        return self._score > self.PASS_SCORE

    # 解析验证回包，一次性设置 score + reason；score 缺失返回 False
    def apply_verify_result(self, data: dict) -> bool:
        """从验证回包 data 解析 score + reason，一次性写入；score 缺失返回 False。"""
        if not isinstance(data, dict):
            data = {}
        score = data.get("score")
        # 仅在评分缺失或为空字符串时视为未返回；数字 0 是合法分值
        if score is None or (isinstance(score, str) and not score.strip()):
            return False
        self._score = self._parse_score(score)
        verify_reason = str(data.get("reason", "") or "").strip()
        if verify_reason:
            self._reason = (self._reason + ("；" if self._reason else "") + verify_reason).strip()
        return True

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

    def to_prompt(self) -> str:
        """返回整个 step 的描述信息：脚本、执行结果、分数、原因。"""
        parts = []
        if self._script:
            parts.append(f"脚本：\n{self._script}")
        if self.output:
            parts.append(f"执行结果：\n{self.output}")
        if self._score > 0:
            parts.append(f"分数：{self._score}")
        if self._reason:
            parts.append(f"原因：{self._reason}")
        return "\n\n".join(parts)
