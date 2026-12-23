"""
AEScriptRunner - 脚本执行器：python / shell / ruby 三种。

每种执行器以对应解释器运行脚本文本，返回 stdout。
执行器本身不持有脚本，仅负责执行；由外部按脚本类型选用。

权限：在 macOS(Darwin) 下用 sandbox-exec 包裹脚本，禁止写入工程目录，
仅允许写入指定的可写目录（SCRIPT_WORK_DIR）；允许读、网络与进程执行；
非 macOS 暂无原生沙箱，仅依赖 prompt 级约束（会打印警告）。
"""
import logging
import os
import platform
import subprocess
from enum import Enum
from typing import Dict, Type, Optional

logger = logging.getLogger(__name__)

# 脚本可写目录（固定：~/Downloads/AE，import 时确保存在；脚本产物持久化便于查看）
# 用 realpath 解析 symlink，sandbox subpath 需要真实路径
SCRIPT_WORK_DIR = os.path.realpath(os.path.expanduser("~/Downloads/AE"))
os.makedirs(SCRIPT_WORK_DIR, exist_ok=True)

# macOS sandbox-exec profile：默认允许一切，拒绝所有文件写入，
# 例外：/dev/null（静默输出）+ SCRIPT_WORK_DIR（脚本可写目录）
_SANDBOX_PROFILE = (
    "(version 1)\n"
    "(allow default)\n"
    "(deny file-write*)\n"
    '(allow file-write* (literal "/dev/null"))\n'
    f'(allow file-write* (subpath "{SCRIPT_WORK_DIR}"))\n'
)

# 平台/沙箱不可用告警只打印一次，避免每次执行刷屏
_sandbox_unavailable_warned = False


class AEScriptType(str, Enum):
    """脚本类型常量枚举"""
    python = "python"
    shell = "shell"
    ruby = "ruby"


class AEScriptRunner:
    """脚本执行器基类：以 [interpreter, flag, script_content] 方式运行脚本。"""

    # 子类覆写：解释器命令与脚本传入 flag
    interpreter: str = ""
    flag: str = ""

    # 构建执行命令；macOS 下用 sandbox-exec 包裹强制全只读
    def _build_command(self, script_content: str) -> list:
        cmd = [self.interpreter, self.flag, script_content]
        if platform.system() == "Darwin":
            return ["sandbox-exec", "-p", _SANDBOX_PROFILE, *cmd]
        global _sandbox_unavailable_warned
        if not _sandbox_unavailable_warned:
            logger.warning(
                "[AEScriptRunner] 当前平台 %s 无原生只读沙箱，脚本以继承的 OS 权限执行"
                "（仅 prompt 级只读约束，未强制）",
                platform.system(),
            )
            _sandbox_unavailable_warned = True
        return cmd

    # 执行脚本内容，返回退出码与程序输出 stdout、stderr；退出码非 0 不抛异常，超时抛 TimeoutExpired
    def run_capture(self, script_content: str, timeout: Optional[float] = 30) -> dict:
        if not self.interpreter or not self.flag:
            raise RuntimeError(f"{type(self).__name__} 未配置 interpreter/flag")
        command = self._build_command(script_content)
        env = {**os.environ, "SCRIPT_WORK_DIR": SCRIPT_WORK_DIR}
        try:
            result = subprocess.run(
                command,
                capture_output=True,
                text=True,
                timeout=timeout,
                stdin=subprocess.DEVNULL,
                env=env,
            )
        except FileNotFoundError:
            # sandbox-exec 不存在等：回退到无沙箱执行并告警（只读未强制）
            global _sandbox_unavailable_warned
            if not _sandbox_unavailable_warned:
                logger.warning(
                    "[AEScriptRunner] sandbox-exec 不可用，回退到无沙箱执行（只读未强制）"
                )
                _sandbox_unavailable_warned = True
            result = subprocess.run(
                [self.interpreter, self.flag, script_content],
                capture_output=True,
                text=True,
                timeout=timeout,
                stdin=subprocess.DEVNULL,
                env=env,
            )
        return {
            "returncode": result.returncode,
            # 确保 stdout、stderr 为字符串
            "stdout": result.stdout if isinstance(result.stdout, str) else str(result.stdout or ""),
            "stderr": result.stderr if isinstance(result.stderr, str) else str(result.stderr or ""),
        }

    # 执行脚本内容返回 stdout；超时默认 30s，None 不限制；退出码非 0 或未配置抛 RuntimeError
    def run(self, script_content: str, timeout: Optional[float] = 30) -> str:
        captured = self.run_capture(script_content, timeout)
        returncode, stdout, stderr = captured["returncode"], captured["stdout"], captured["stderr"]
        if returncode != 0:
            logger.info(
                "[%s] 脚本执行结果: 失败 returncode=%d\nstdout: %s\nstderr: %s",
                self.interpreter, returncode, stdout.strip(), stderr.strip()
            )
            raise RuntimeError(
                f"{self.interpreter} 执行失败(returncode={returncode})\n"
                f"  stdout: {stdout.strip()}\n"
                f"  stderr: {stderr.strip()}"
            )
        logger.info("[%s] 脚本执行结果: 成功\n%s", self.interpreter, stdout)
        return stdout


class AEPythonRunner(AEScriptRunner):
    """Python 脚本执行器：python -c <script>"""

    interpreter = "python"
    flag = "-c"


class AEShellRunner(AEScriptRunner):
    """Shell 脚本执行器：sh -c <script>"""

    interpreter = "sh"
    flag = "-c"


class AERubyRunner(AEScriptRunner):
    """Ruby 脚本执行器：ruby -e <script>"""

    interpreter = "ruby"
    flag = "-e"


# 脚本类型 -> 执行器类
RUNNER_MAP: Dict[AEScriptType, Type[AEScriptRunner]] = {
    AEScriptType.python: AEPythonRunner,
    AEScriptType.shell: AEShellRunner,
    AEScriptType.ruby: AERubyRunner,
}


# 按脚本类型取执行器实例；未知类型抛 ValueError
def get_runner(script_type: str) -> AEScriptRunner:
    cls = RUNNER_MAP.get(script_type)
    if cls is None:
        raise ValueError(f"未知脚本类型: {script_type!r}，应为 {tuple(RUNNER_MAP.keys())} 之一")
    return cls()
