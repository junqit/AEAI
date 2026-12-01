"""AEDirectoryContext - 目录级 Context：提供脚本环境探测（供 _build_info API 返回）。"""
import os
import shutil
import subprocess
import logging
from typing import Optional

from .AEBaseContext import AEBaseContext
from .AEContextType import AEContextType

logger = logging.getLogger(__name__)


class AEDirectoryContext(AEBaseContext):
    """目录级 Context：提供脚本环境探测（供 _build_info API 返回系统/脚本信息）。"""

    # 可探测的脚本语言
    SCRIPT_LANGUAGES = ["ruby", "python", "zsh"]

    PACKAGE_COMMANDS = {
        "python": ["pip", "list", "--format=freeze"],
        "ruby": ["gem", "list", "--no-versions"],
        "node": ["npm", "list", "-g", "--depth=0", "--parseable"],
        "perl": ["cpan", "-l"],
        "php": ["composer", "global", "show", "--name-only"],
        "lua": ["luarocks", "list", "--porcelain"],
        "go": ["go", "list", "..."],
        "rust": ["cargo", "install", "--list"],
    }

    def __init__(self, space: str = ""):
        super().__init__(context_type=AEContextType.directory, space=space)
        self._scripts_cache: Optional[list] = None

    def _discover_scripts(self) -> list:
        """查找当前电脑内所有可用的脚本语言，结果缓存只执行一次"""
        if self._scripts_cache is not None:
            return self._scripts_cache
        scripts = []
        for name in self.SCRIPT_LANGUAGES:
            if shutil.which(name):
                scripts.append(self._get_script_info(name))
        self._scripts_cache = scripts
        return scripts

    def refresh_scripts(self):
        """外部触发重新扫描脚本信息"""
        self._scripts_cache = None

    @staticmethod
    def _subprocess_env() -> dict:
        """subprocess 环境变量，禁用 brew 自动更新等阻塞行为"""
        env = os.environ.copy()
        env["HOMEBREW_NO_AUTO_UPDATE"] = "1"
        env["HOMEBREW_NO_INSTALL_CLEANUP"] = "1"
        return env

    @staticmethod
    def _get_script_info(scriptname: str) -> dict:
        version = ""
        env = AEDirectoryContext._subprocess_env()
        try:
            result = subprocess.run(
                [scriptname, "--version"],
                capture_output=True, text=True, timeout=5, env=env
            )
            version = result.stdout.strip() or result.stderr.strip()
        except Exception:
            pass
        packages = AEDirectoryContext._get_packages(scriptname)
        return {"scriptname": scriptname, "version": version, "packages": packages}

    @staticmethod
    def _get_packages(scriptname: str) -> list:
        """获取脚本语言已安装的库列表"""
        cmd = AEDirectoryContext.PACKAGE_COMMANDS.get(scriptname)
        if not cmd:
            return []
        if not shutil.which(cmd[0]):
            return []
        env = AEDirectoryContext._subprocess_env()
        try:
            result = subprocess.run(cmd, capture_output=True, text=True, timeout=15, env=env)
            if result.returncode == 0:
                lines = result.stdout.strip().splitlines()
                return [line.strip() for line in lines if line.strip()]
        except Exception:
            pass
        return []
