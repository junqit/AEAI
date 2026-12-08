"""AEScriptSystem - 系统环境探测。

获取当前系统环境、版本信息，以及已安装的脚本运行时及其库列表。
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
    """系统环境探测：系统信息 + 脚本运行时版本 + 已装库。"""

    # 获取当前系统环境与版本信息
    @staticmethod
    def get_system_info() -> str:
        return f"OS: {platform.system()} {platform.release()} ({platform.machine()})"

    # 获取单个脚本运行时的版本与路径
    @staticmethod
    def get_runtime_info(name: str) -> str:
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
    def get_installed_libs(name: str) -> str:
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

    # 获取完整环境信息：系统 + 所有脚本运行时 + 已装库
    @staticmethod
    def get_env_info() -> str:
        parts = [AEScriptSystem.get_system_info()]
        for name in _SCRIPT_RUNTIMES:
            parts.append(AEScriptSystem.get_runtime_info(name))
            libs = AEScriptSystem.get_installed_libs(name)
            if libs:
                parts.append(libs)
        return "\n".join(parts)
