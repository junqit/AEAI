"""AEScriptSystem - 系统环境探测（单例）。

获取当前系统环境、版本信息，以及支持的各脚本类型的版本与已安装工具包。
首次探测后缓存结构化数据，后续直接取缓存。
"""
import logging
import platform
import shutil
import subprocess
from typing import Dict, List

from Tools.Scrips.AEScriptRunner import RUNNER_MAP, SCRIPT_WORK_DIR

logger = logging.getLogger(__name__)

# 各脚本解释器的已安装工具包查询命令；shell 没有包管理器，列出 Homebrew 已安装的工具
_INTERPRETER_PKG_CMDS = {
    "python": ["pip", "list", "--format=freeze"],
    "ruby": ["gem", "list"],
    "sh": ["brew", "list", "--versions"],
}


class AEScriptSystem:
    """系统环境探测（单例）：系统信息 + 脚本运行时版本 + 已装库。首次探测后缓存。"""

    _instance = None

    def __new__(cls):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._detect()
        return cls._instance

    def __init__(self):
        pass

    # ==================== 探测（首次构造时执行一次）====================

    def _detect(self) -> None:
        self._system_info: str = self._detect_system_info()
        self._work_dir: str = self._detect_work_dir()
        self._runtimes: Dict[str, dict] = {}
        for script_type, runner in RUNNER_MAP.items():
            self._runtimes[script_type.value] = self._detect_runtime(runner.interpreter)
        logger.info("[AEScriptSystem] 环境探测完成（单例缓存）")

    # 探测系统信息
    @staticmethod
    def _detect_system_info() -> str:
        return f"操作系统 {platform.system()}，内核版本 {platform.release()}，架构 {platform.machine()}"

    # 探测脚本可写目录
    @staticmethod
    def _detect_work_dir() -> str:
        return SCRIPT_WORK_DIR

    # 探测单个脚本解释器：版本、路径、已安装工具包
    @staticmethod
    def _detect_runtime(interpreter: str) -> dict:
        path = shutil.which(interpreter)
        if not path:
            return {"version": "", "path": "", "libs": []}
        version = ""
        try:
            result = subprocess.run([interpreter, "--version"], capture_output=True, text=True, timeout=5)
            # 版本输出可能多行（如 sh），只取首行
            output = (result.stdout or result.stderr).strip()
            version = output.splitlines()[0] if output else ""
        except Exception:
            pass
        libs: List[str] = []
        pkg_cmd = _INTERPRETER_PKG_CMDS.get(interpreter)
        if pkg_cmd and shutil.which(pkg_cmd[0]):
            try:
                result = subprocess.run(pkg_cmd, capture_output=True, text=True, timeout=15)
                # 有输出即采用，不看退出码：brew list 遇到个别异常 tap 时会以非 0 退出，但已安装列表仍会输出
                libs = [l.strip() for l in result.stdout.strip().splitlines() if l.strip()]
            except Exception:
                pass
        return {"version": version, "path": path, "libs": libs}

    # ==================== 公开接口（从缓存取）====================

    # 系统环境与版本信息
    def get_system_info(self) -> str:
        return self._system_info

    # 脚本可写目录
    def get_work_dir(self) -> str:
        return self._work_dir


    # 各已安装脚本类型的信息文本：脚本名称、版本、解释器路径、已安装工具包，各类型之间用「；」分隔
    def get_scripts_info(self) -> str:
        items = []
        for name, info in self._runtimes.items():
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

