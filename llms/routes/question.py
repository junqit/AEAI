"""
Question Route - 接收 question 请求，调用单个 LLM
并发控制由各 Provider 自身的 per-provider 信号量管理，route 层不再持有线程池
"""
from fastapi import APIRouter, HTTPException
from datetime import datetime
from pydantic import BaseModel
from typing import Optional, List, Dict, Any
import json
import logging

import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent))

from question.AEQuestion import AELLMType, AEQuestion, AELLMInputType, AELLMOutputFormat
from AELlmManager import get_ae_llm_manager
from common.AELLMKeys import AE_LLM_TYPE

# 配置日志
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - [%(filename)s:%(lineno)d] - %(message)s',
    datefmt='%Y-%m-%d %H:%M:%S'
)
logger = logging.getLogger(__name__)


class AEQuestionRequest(BaseModel):
    """Question 请求模型 - 接收已组装好的数据"""
    messages: List[Dict[str, Any]]  # 已组装好的消息列表（包含 user、assistant 等）
    llm_type: Optional[str] = "claude"  # LLM 类型
    temperature: float = 0.7  # 采样温度（0.0-1.0，默认 0.7）
    input_format: Optional[str] = None  # 请求的格式：text、image、video；未传时按 text 处理
    output_format: Optional[str] = None  # 输出格式：text、image、video；未传时按 text 处理
    system: Optional[str] = None  # 系统提示词
    tools: Optional[List[Dict[str, Any]]] = None  # 工具列表
    context: Optional[Dict[str, Any]] = None  # 上下文信息

    class Config:
        json_schema_extra = {
            "example": {
                "messages": [
                    {"role": "user", "content": "请解释什么是 Python 装饰器"}
                ],
                "llm_type": "claude",
                "system": "你是一个 Python 专家"
            }
        }


class AEQuestionResponse(BaseModel):
    """Question 响应模型 - 透传 result（{result, usage, status, error, elapsed_seconds, llm_type}）"""
    result: Optional[Any] = None
    usage: Dict[str, Any] = {}
    status: str
    error: Optional[str] = None
    elapsed_seconds: float
    llm_type: Optional[str] = None


router = APIRouter(prefix="/aellms/question", tags=["question"])


@router.post("", response_model=AEQuestionResponse)
async def process_question(request: AEQuestionRequest):
    """
    处理 question 请求，调用单个 LLM
    并发控制由各 Provider 自身的 per-provider 信号量管理，route 层不再控制并行

    认证：通过全局中间件统一验证 API Key

    Args:
        request: 包含已组装好的 messages 和可选参数的请求

    Returns:
        AEQuestionResponse: 处理结果
    """
    request_id = f"{datetime.now().timestamp()}"
    logger.info(f"📥 [Request-{request_id}] 收到请求 - llm_type={request.llm_type}, messages_count={len(request.messages)}")
    logger.debug(f"📋 [Request-{request_id}] 请求详情 - messages={request.messages}")

    start_time = datetime.now()

    try:
        # 解析 LLM 类型
        llm_type_map = {
            "claude": AELLMType.CLAUDE,
            "chatgpt": AELLMType.CHATGPT,
            "deepseek": AELLMType.DEEPSEEK,
            "gemini": AELLMType.GEMINI,
            "zhipu": AELLMType.ZHIPU,
            "qwen": AELLMType.QWEN
        }
        llm_type = llm_type_map.get(request.llm_type.lower()) if request.llm_type else None
        if request.llm_type and not llm_type:
            error_msg = f"不支持的 LLM 类型: {request.llm_type}"
            logger.error(f"❌ [Request-{request_id}] {error_msg}")
            raise HTTPException(
                status_code=400,
                detail=error_msg
            )

        logger.info(f"🔄 [Request-{request_id}] 开始处理 - LLM={llm_type.value if llm_type else None}")

        # 解析输出格式；无法识别时按文字处理
        try:
            output_format = AELLMOutputFormat((request.output_format or "text").lower())
        except ValueError:
            output_format = AELLMOutputFormat.text

        # 解析请求的格式；无法识别时按文字处理
        try:
            input_format = AELLMInputType((request.input_format or "text").lower())
        except ValueError:
            input_format = AELLMInputType.text

        # 创建 AEQuestion 对象
        question = AEQuestion(
            messages=request.messages,
            llm_type=llm_type,
            input_format=input_format,
            output_format=output_format,
            temperature=request.temperature,
        )

        # 获取 AELlmManager 实例并调用
        manager = get_ae_llm_manager()

        # 每个请求使用独立的进度回调：仅把内容拼接进 question（think/delta），不逐 delta 打印，避免日志刷屏
        def _think_cb(info: Dict[str, Any]) -> None:
            question.feed_think(info)

        def _delta_cb(info: Dict[str, Any]) -> None:
            question.feed_delta(info)

        logger.info(f"🚀 [Request-{request_id}] [LLM-{llm_type.value if llm_type else None}] 调用 LLM")

        # 调用 LLM（并发控制由 provider 层 per-provider 信号量管理）
        result = await manager.generate(question, think_process=_think_cb, delta_process=_delta_cb)
        logger.info(
            f"🧩 [Request-{request_id}] 内容拼接完成 - "
            f"think_length={len(question.think_content)}, delta_length={len(question.delta_content)}"
        )

        elapsed = (datetime.now() - start_time).total_seconds()

        # 补入请求元数据 llm_type，随 result 一起透传返回
        result[AE_LLM_TYPE] = request.llm_type

        # 打印整个 result
        if result.get("status") == "success":
            logger.info(f"✅ [Request-{request_id}] 请求完成 - llm_type={request.llm_type}, elapsed={elapsed:.2f}s, result={json.dumps(result, ensure_ascii=False)}")
        else:
            logger.error(f"❌ [Request-{request_id}] 请求失败 - llm_type={request.llm_type}, elapsed={elapsed:.2f}s, result={json.dumps(result, ensure_ascii=False)}")

        # 返回整个 result（透传 {content, usage, status, error, elapsed_seconds, llm_type}）
        return result

    except HTTPException:
        elapsed = (datetime.now() - start_time).total_seconds()
        logger.error(f"❌ [Request-{request_id}] HTTP 异常 - elapsed={elapsed:.2f}s")
        raise
    except Exception as e:
        elapsed = (datetime.now() - start_time).total_seconds()
        error_msg = f"Failed to process question: {str(e)}"
        logger.error(f"❌ [Request-{request_id}] 未知错误 - elapsed={elapsed:.2f}s, error={error_msg}", exc_info=True)
        raise HTTPException(
            status_code=500,
            detail=error_msg
        )
