"""AEScriptSystem - 系统环境探测（单例）。

获取当前系统环境、版本信息，以及已安装的脚本运行时及其库列表。
首次探测后缓存结构化数据，后续直接取缓存。
"""
import logging
import platform
import shutil
import subprocess
from typing import Dict, List

logger = logging.getLogger(__name__)

# 脚本运行时与其包管理命令的映射
_SCRIPT_RUNTIMES = {
    "python": ["pip", "list", "--format=freeze"],
    "ruby": ["gem", "list"],
    "zsh": ["brew", "list", "--versions"],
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
        for name in _SCRIPT_RUNTIMES:
            self._runtimes[name] = self._detect_runtime(name)
        logger.info("[AEScriptSystem] 环境探测完成（单例缓存）")

    # 探测系统信息
    @staticmethod
    def _detect_system_info() -> str:
        return f"OS: {platform.system()} {platform.release()} ({platform.machine()})"

    # 探测脚本可写目录
    @staticmethod
    def _detect_work_dir() -> str:
        from Tools.Scrips.AEScriptRunner import SCRIPT_WORK_DIR
        return SCRIPT_WORK_DIR

    # 探测单个脚本运行时：版本、路径、已装库
    @staticmethod
    def _detect_runtime(name: str) -> dict:
        path = shutil.which(name)
        if not path:
            return {"installed": False, "version": "", "path": "", "libs": []}
        version = ""
        try:
            result = subprocess.run([name, "--version"], capture_output=True, text=True, timeout=5)
            version = (result.stdout or result.stderr).strip()
        except Exception:
            pass
        libs: List[str] = []
        pkg_cmd = _SCRIPT_RUNTIMES.get(name)
        if pkg_cmd and shutil.which(pkg_cmd[0]):
            # zsh 用 brew list --versions，其他用各自包管理器
            cmd = pkg_cmd if name != "zsh" else ["brew", "list", "--versions"]
            try:
                result = subprocess.run(cmd, capture_output=True, text=True, timeout=15)
                if result.returncode == 0:
                    libs = [l.strip() for l in result.stdout.strip().splitlines() if l.strip()]
            except Exception:
                pass
        return {"installed": True, "version": version, "path": path, "libs": libs}

    # ==================== 公开接口（从缓存取）====================

    # 系统环境与版本信息
    def get_system_info(self) -> str:
        return self._system_info

    # 脚本可写目录
    def get_work_dir(self) -> str:
        return self._work_dir

    # 所有已安装的脚本运行时名称列表
    def get_installed_runtimes(self) -> List[str]:
        return [name for name, info in self._runtimes.items() if info["installed"]]

    # 单个脚本运行时的版本
    def get_runtime_version(self, name: str) -> str:
        info = self._runtimes.get(name)
        return info["version"] if info and info["installed"] else ""

    # 单个脚本运行时的路径
    def get_runtime_path(self, name: str) -> str:
        info = self._runtimes.get(name)
        return info["path"] if info and info["installed"] else ""

    # 单个脚本运行时已安装的库列表
    def get_runtime_libs(self, name: str) -> List[str]:
        info = self._runtimes.get(name)
        return info["libs"] if info else []

    # 完整环境信息（系统 + 可写目录 + 所有运行时 + 已装库）
    def get_env_info(self) -> str:
        parts = [self._system_info, f"可写目录: {self._work_dir}"]
        for name, info in self._runtimes.items():
            if not info["installed"]:
                parts.append(f"{name}: 未安装")
                continue
            parts.append(f"{name} {info['version']} ({info['path']})")
            if info["libs"]:
                parts.append(f"  已装库({len(info['libs'])}): {', '.join(info['libs'][:30])}")
        return "\n".join(parts)
