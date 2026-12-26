"""AEScript - 单个脚本的执行。

按脚本类型执行一段脚本文本，每次执行的步骤记录为一个 AEScriptStep，按执行顺序保存；
验证脚本的实际运行结果记录在对应的步骤上。
"""
import logging
import subprocess
from typing import List, Optional

from Tools.Scrips.AEScriptRunner import AEScriptType, get_runner
from Roles.capability.execute.Script.AEScriptStep import AEScriptStep

logger = logging.getLogger(__name__)


class AEScript:
    """单个脚本：绑定脚本类型与是否需要写文件；每次执行的步骤记录为一个 AEScriptStep，依次保存在内部列表中。"""

    def __init__(self, script_type: str, write: bool = False):
        """
        初始化

        Args:
            script_type: 脚本类型，python / shell / ruby 之一；其他值抛出 ValueError
            write: 是否需要写文件
        """
        self.script_type = AEScriptType(script_type).value
        self.write = write
        self._steps: List[AEScriptStep] = []

    # 执行一段脚本，本次执行的步骤记录为 AEScriptStep 并加入内部列表；执行失败不抛异常，失败原因记入 step.error
    def run(self, script: str, timeout: Optional[float] = 30) -> None:
        step = AEScriptStep(script=script)
        try:
            captured = get_runner(self.script_type).run_capture(script, timeout)
        except subprocess.TimeoutExpired as e:
            step.error = f"脚本执行超时，上限 {timeout} 秒"
            step.stdout = self.merge_output(e.stdout, e.stderr)
        except Exception as e:
            step.error = str(e)
        else:
            if captured["returncode"] != 0:
                step.error = f"执行失败，退出码 {captured['returncode']}"
                step.stdout = self.merge_output(captured["stdout"], captured["stderr"])
            else:
                step.stdout = captured["stdout"]
        self._steps.append(step)
        if step.error:
            logger.info("[AEScript] %s 脚本执行失败: %s", self.script_type, step.error)
        else:
            logger.info("[AEScript] %s 脚本执行成功", self.script_type)

    # 最近一次执行的步骤；尚未执行时返回 None
    def get_last_step(self) -> Optional[AEScriptStep]:
        return self._steps[-1] if self._steps else None

    # 已执行的次数
    def get_attempts(self) -> int:
        return len(self._steps)

    # 运行验证脚本：不记入执行步骤，返回退出码与程序输出
    def run_verify_script(self, script_type: str, script: str, timeout: Optional[float] = 30) -> dict:
        return get_runner(script_type).run_capture(script, timeout)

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
