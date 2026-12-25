"""
AECapability - LLM 能力协议（Protocol，非父类）。

规范三件事：
  1. 能力：Provider / Model 支持什么（请求类型、输出格式、上限）
  2. 触发条件：什么场景下该选此 Provider（请求的格式匹配）
  3. 接收参数：调用方应传哪些参数（必选 / 可选），参数值用于规范输出

协议用途：供 RAG 或路由层按能力描述检索 / 匹配合适的 Provider，
参数清单用于规范调用方构建请求时的参数组装。
"""
from dataclasses import dataclass, field
from typing import List, Set, Any, Optional
from common.AELLMEnums import AELLMType, AELLMInputType, AELLMOutputFormat
from common.AELLMKeys import AE_INPUT_FORMAT, AE_LLM_TYPE, AE_MESSAGES, AE_OUTPUT_FORMAT, AE_TEMPERATURE


@dataclass
class AEParamSpec:
    """参数规范：描述一个参数的名称、类型、是否必选、取值范围与用途。"""
    name: str
    required: bool = False
    param_type: str = "str"           # str / int / float / bool / list / dict
    default: Any = None
    min_value: Optional[float] = None
    max_value: Optional[float] = None
    description: str = ""

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "required": self.required,
            "type": self.param_type,
            "default": self.default,
            "min": self.min_value,
            "max": self.max_value,
            "description": self.description,
        }


@dataclass
class AECapability:
    """能力协议：声明能力、触发条件与接收参数，供 RAG 检索匹配 + 规范输出。"""

    # ==================== 标识 ====================
    llm_type: AELLMType
    name: str = ""                     # 能力名称（如 "Qwen 多模态问答"）

    # ==================== 1. 能力 ====================
    output_formats: Set[AELLMOutputFormat] = field(default_factory=lambda: {AELLMOutputFormat.text})
    # 支持的请求类型
    input_formats: Set[AELLMInputType] = field(default_factory=lambda: {AELLMInputType.text})
    max_context_tokens: int = 0
    max_output_tokens: int = 0
    supports_streaming: bool = False
    supports_tool_calls: bool = False

    # ==================== 2. 触发条件 ====================
    # 满足以下条件时，此能力可被选中（RAG 按这些字段匹配）
    trigger_input_formats: Set[AELLMInputType] = field(default_factory=lambda: {AELLMInputType.text})
    trigger_keywords: List[str] = field(default_factory=list)   # RAG 关键词检索用

    # ==================== 3. 接收参数（规范输出） ====================
    params: List[AEParamSpec] = field(default_factory=lambda: [
        AEParamSpec(name=AE_MESSAGES, required=True, param_type="list", description="消息列表"),
        AEParamSpec(name=AE_OUTPUT_FORMAT, required=False, param_type="str", default="text", description="输出格式"),
        AEParamSpec(name=AE_TEMPERATURE, required=False, param_type="float", default=0.7, min_value=0.0, max_value=1.0, description="采样温度"),
        AEParamSpec(name="max_tokens", required=False, param_type="int", default=4096, min_value=1, description="最大生成 token"),
        AEParamSpec(name=AE_INPUT_FORMAT, required=False, param_type="str", default="text", description="请求的格式"),
    ])

    # ==================== 匹配方法（供 RAG / 路由调用） ====================

    def get_param(self, name: str) -> Optional[AEParamSpec]:
        """按名称取参数规范。"""
        for p in self.params:
            if p.name == name:
                return p
        return None

    def to_dict(self) -> dict:
        return {
            AE_LLM_TYPE: self.llm_type.value,
            "name": self.name,
            "output_formats": [f.value for f in self.output_formats],
            "input_formats": [t.value for t in self.input_formats],
            "max_context_tokens": self.max_context_tokens,
            "max_output_tokens": self.max_output_tokens,
            "supports_streaming": self.supports_streaming,
            "supports_tool_calls": self.supports_tool_calls,
            "trigger_input_formats": [t.value for t in self.trigger_input_formats],
            "trigger_keywords": self.trigger_keywords,
            "params": [p.to_dict() for p in self.params],
        }
