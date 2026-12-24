"""AEScript - 单个脚本的执行。

按脚本类型执行一段脚本文本，每次执行的步骤记录为一个 AEScriptStep，按执行顺序保存；
并提供脚本背景信息（脚本名称、版本、已安装的工具链）。
"""
import logging
import subprocess
from typing import List, Optional

from Tools.Scrips.AEScriptRunner import AEScriptType, get_runner
from Roles.capability.execute.Script.AEScriptStep import AEScriptStep
from Roles.capability.execute.Script.AEScriptSystem import AEScriptSystem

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
            step.error = f"脚本执行超时（{timeout}s）"
            step.stdout = self._merge_output(e.stdout, e.stderr)
        except Exception as e:
            step.error = str(e)
        else:
            if captured["returncode"] != 0:
                step.error = f"执行失败，退出码 {captured['returncode']}"
                step.stdout = self._merge_output(captured["stdout"], captured["stderr"])
            else:
                step.stdout = captured["stdout"]
        self._steps.append(step)
        logger.info("[AEScript] %s 脚本执行结果: %s\n程序输出:\n%s", self.script_type, step.error or "成功", step.stdout)

    # 最近一次执行的步骤；尚未执行时返回 None
    def get_last_step(self) -> Optional[AEScriptStep]:
        return self._steps[-1] if self._steps else None

    # 全部执行步骤，按执行顺序
    def get_steps(self) -> List[AEScriptStep]:
        return list(self._steps)

    # 已执行的次数
    def get_attempts(self) -> int:
        return len(self._steps)

    # 脚本背景信息：脚本名称、版本、已安装的工具链（数据取自 AEScriptSystem 的探测结果）；需要写文件时附上可写目录
    def get_background_info(self) -> str:
        system = AEScriptSystem()
        info = system.get_script_info(self.script_type)
        parts = [f"脚本名称 {self.script_type}"]
        if info["version"]:
            parts.append(f"版本 {info['version']}")
        if info["libs"]:
            parts.append(f"已安装的工具链 {', '.join(info['libs'])}")
        if self.write:
            parts.append(f"可写目录 {system.get_work_dir()}")
        return "，".join(parts)

    # 合并程序输出：stdout 在前，stderr 非空时在其后标出；超时时已输出的内容是字节，先转成文本
    @staticmethod
    def _merge_output(stdout, stderr) -> str:
        texts = []
        for value in (stdout, stderr):
            if isinstance(value, bytes):
                value = value.decode("utf-8", errors="replace")
            texts.append(value or "")
        if texts[1]:
            return f"{texts[0]}\n-- stderr --\n{texts[1]}" if texts[0] else texts[1]
        return texts[0]
