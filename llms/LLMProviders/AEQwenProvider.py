"""
AE Qwen Provider - Qwen (通义千问) API 提供商
负责组装 Qwen API 需要的所有信息
"""
import sys
import logging
from pathlib import Path

# 添加项目根目录到路径
sys.path.insert(0, str(Path(__file__).parent.parent))

from typing import Optional, Callable, Dict, Any
from .AEBaseProvider import AEBaseProvider
from common.AELLMEnums import AELLMType
from AEQuestion import AEQuestion

# 配置日志
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - [%(filename)s:%(lineno)d] - %(message)s',
    datefmt='%Y-%m-%d %H:%M:%S'
)
logger = logging.getLogger(__name__)


class AEQwenProvider(AEBaseProvider):
    """Qwen API 提供商"""
    LLM_TYPE = AELLMType.QWEN.value

    # 本地部署模型，默认 2 并行
    MAX_CONCURRENCY: int = 2

    def __init__(self):
        super().__init__()
        self.qwen_model = None

    def load(self):
        """加载 Qwen API"""
        if self.is_loaded:
            logger.info(f"{self.name} 已加载，跳过重复加载")
            return

        try:
            # 导入 Qwen 模型类
            from llm.qwen import get_qwen_model

            logger.info(f"🔄 正在初始化 {self.name}...")
            self.qwen_model = get_qwen_model()

            # 加载配置
            self.qwen_model.load()

            self.is_loaded = True
            logger.info(f"✅ {self.name} 加载成功!")

        except Exception as e:
            logger.error(f"❌ {self.name} 加载失败：{str(e)}", exc_info=True)
            raise

    def _generate(self, question: AEQuestion,
                  think_process: Optional[Callable[[Dict[str, Any]], None]] = None,
                  delta_process: Optional[Callable[[Dict[str, Any]], None]] = None) -> dict:
        try:
            if not self.is_loaded:
                self.load()

            messages = self._prepare_messages(question)

            result = self.qwen_model.generate(
                messages=messages,
                auth_key=self.auth_key,
                temperature=question.temperature,
                think_process=think_process,
                delta_process=delta_process,
            )

            if isinstance(result, dict) and "error" in result:
                raise Exception(result["error"])
            return result

        except Exception as e:
            logger.error(f"❌ Qwen API 调用失败：{str(e)}", exc_info=True)
            raise

    def get_status(self) -> dict:
        """获取提供商状态"""
        status = super().get_status()
        status["model"] = self.model_path
        status["base_url"] = self.base_url
        return status

    def cleanup(self):
        """清理 Qwen 资源"""
        # Qwen 本地 API 不需要特殊清理
        self.is_loaded = False
        logger.info(f"🧹 {self.name} cleaned up")
