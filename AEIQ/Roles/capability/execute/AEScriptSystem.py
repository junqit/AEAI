"""AEScriptSystem - 系统环境探测（单例）。

获取当前系统环境、版本信息，以及已安装的脚本运行时及其库列表。
首次探测后缓存，后续直接取缓存。
"""
import logging
import platform
import shutil
import subprocess

logger = logging.getLogger(__name__)

# 脚本运行时与其包管理命令的映射
_SCRIPT_RUNTIMES = {
    "python": ["pip", "list", "--format=freeze"],
    "ruby": ["gem", "list"],
    "zsh": None,
}


class AEScriptSystem:
    """系统环境探测（单例）：系统信息 + 脚本运行时版本 + 已装库。首次探测后缓存。"""

    _instance = None
    _env_info: str = ""

    def __new__(cls):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._detect()
        return cls._instance

    # 首次构造时探测全部环境信息并缓存
    def _detect(self) -> None:
        parts = [self._get_system_info()]
        for name in _SCRIPT_RUNTIMES:
            parts.append(self._get_runtime_info(name))
            libs = self._get_installed_libs(name)
            if libs:
                parts.append(libs)
        self._env_info = "\n".join(parts)
        logger.info("[AEScriptSystem] 环境探测完成（单例缓存）")

    # 获取当前系统环境与版本信息
    @staticmethod
    def _get_system_info() -> str:
        return f"OS: {platform.system()} {platform.release()} ({platform.machine()})"

    # 获取单个脚本运行时的版本与路径
    @staticmethod
    def _get_runtime_info(name: str) -> str:
        path = shutil.which(name)
        if not path:
            return f"{name}: 未安装"
        version = ""
        try:
            result = subprocess.run([name, "--version"], capture_output=True, text=True, timeout=5)
            version = (result.stdout or result.stderr).strip()
        except Exception:
            pass
        return f"{name} {version} ({path})"

    # 获取单个脚本运行时已安装的库列表
    @staticmethod
    def _get_installed_libs(name: str) -> str:
        pkg_cmd = _SCRIPT_RUNTIMES.get(name)
        if not pkg_cmd or not shutil.which(pkg_cmd[0]):
            return ""
        try:
            result = subprocess.run(pkg_cmd, capture_output=True, text=True, timeout=15)
            if result.returncode == 0:
                libs = [l.strip() for l in result.stdout.strip().splitlines() if l.strip()]
                return f"  已装库({len(libs)}): {', '.join(libs[:30])}"
        except Exception:
            pass
        return ""

    # 获取完整环境信息（从缓存取）
    def get_env_info(self) -> str:
        return self._env_info
