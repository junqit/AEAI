"""AEScript - 一次脚本的执行与结论。

一个实例对应一次任务脚本的执行：记录任务脚本及其运行结果、为它编写的验证脚本及其实际运行结果、验证结论与原因。
验证结论由 LLM 对照完成标准给出，只有达成与未达成，不包含评分。
"""
import logging
import subprocess

from Tools.Scrips.AEScriptRunner import AEScriptType, get_runner

logger = logging.getLogger(__name__)

# 验证结论中表示达成与未达成的文字写法
_PASSED_WORDS = ("true", "yes", "y", "1", "是", "达成")
_FAILED_WORDS = ("false", "no", "n", "0", "否", "未达成")


class AEScript:
    """一次脚本的执行与结论：任务脚本与运行结果、验证脚本与运行结果、验证结论与原因。"""

    def __init__(self, script_type: str, write: bool = False):
        """
        初始化

        Args:
            script_type: 脚本类型，python / shell / ruby 之一；其他值抛出 ValueError
            write: 是否需要写文件
        """
        self.script_type = AEScriptType(script_type).value
        self.write = write
        # 任务脚本及其运行结果；运行出错时 error 为错误原因
        self.script = ""
        self.output = ""
        self.error = ""
        # 验证脚本及其实际运行结果
        self.verify_script = ""
        self.verification = "验证脚本尚未运行"
        # LLM 给出的验证结论与原因
        self.passed = False
        self.reason = ""

    # 执行任务脚本并记录运行结果；运行出错不抛异常，错误原因记入 error
    def run(self, script: str, timeout: float = 30) -> None:
        self.script = script
        try:
            captured = get_runner(self.script_type).run_capture(script, timeout)
        except subprocess.TimeoutExpired as e:
            self.error = f"脚本执行超时，上限 {timeout} 秒"
            self.output = self.merge_output(e.stdout, e.stderr)
        except Exception as e:
            self.error = str(e)
        else:
            self.output = captured["stdout"] if captured["returncode"] == 0 else self.merge_output(captured["stdout"], captured["stderr"])
            if captured["returncode"] != 0:
                self.error = f"执行失败，退出码 {captured['returncode']}"
        if self.error:
            logger.info("[AEScript] %s 脚本执行失败: %s", self.script_type, self.error)
        else:
            logger.info("[AEScript] %s 脚本执行成功", self.script_type)

    # 任务脚本的运行结果：出错时为错误原因与程序输出，否则为程序输出
    @property
    def result(self) -> str:
        if self.error and self.output:
            return f"{self.error}\n程序输出：\n{self.output}"
        return self.error or self.output

    # 运行验证脚本并记录它的实际运行结果；运行出错不抛异常，出错信息记入运行结果
    def run_verify(self, script_type: str, script: str, timeout: float = 30) -> None:
        self.verify_script = script
        try:
            captured = get_runner(script_type).run_capture(script, timeout)
        except Exception as e:
            self.verification = f"验证脚本运行出错：{e}"
            return
        output = self.merge_output(captured["stdout"], captured["stderr"])
        if captured["returncode"] != 0:
            output = f"验证脚本运行出错，退出码 {captured['returncode']}\n{output}"
        self.verification = output if output.strip() else "验证脚本没有输出任何内容"

    # 记录验证脚本未能提供时的情况，例如 LLM 没有给出可运行的验证脚本
    def mark_unverified(self, reason: str) -> None:
        self.verify_script = ""
        self.verification = f"验证脚本运行出错：{reason}"

    # 解析 LLM 的验证结论，设置是否达成与原因；结论缺失或无法识别返回 False
    def apply_verdict(self, data: dict) -> bool:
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
        self.passed = passed
        reason = str(data.get("reason", "") or "").strip()
        if reason:
            self.reason = (self.reason + ("；" if self.reason else "") + reason).strip()
        return True

    # 修正脚本时提供给 LLM 的描述：任务脚本、验证结果、运行结果、验证结论与原因
    def to_prompt(self) -> str:
        parts = [f"脚本：\n{self.script}"]
        parts.append(f"验证脚本的运行结果：\n{self.verification}")
        if self.result:
            parts.append(f"运行结果：\n{self.result}")
        parts.append(f"验证结论：{'达成' if self.passed else '未达成'}")
        if self.reason:
            parts.append(f"原因：{self.reason}")
        return "\n\n".join(parts)

    # 合并程序输出：stdout 在前，stderr 非空时在其后标出；超时时已输出的内容是字节，先转成文本
    @staticmethod
    def merge_output(stdout, stderr) -> str:
        texts = []
        for value in (stdout, stderr):
            if isinstance(value, bytes):
                value = value.decode("utf-8", errors="replace")
            texts.append(value or "")
        if texts[1]:
            return f"{texts[0]}\n-- stderr --\n{texts[1]}" if texts[0] else texts[1]
        return texts[0]
