import json
import re
import logging
from dataclasses import dataclass, field
from typing import List, Dict, Any, Optional

from common.aellm_enums import AELLMType, AEAiLevel
from Roles.RoleBase.AERoleType import AEConentRole, AE_ROLE
from WorkFlows.FlowWork.AEFlowOutput import AE_OUT_DATA
from WorkFlows.FlowWork.AEFlowInfo import AE_CONTENT

logger = logging.getLogger(__name__)


# LLM 生成占位符：{{描述}}；发送时作模板占位，回包由 LLM 替换
def llm_generate(description: str = "描述信息") -> str:
    return "{{" + description + "}}"


# 占位符正则：{{...}} 形式的字符串均为 LLM 占位符
LLM_PLACEHOLDER_RE = re.compile(r"^\{\{(.+)\}\}$")


# 判断 value 是否为 LLM 占位符（{{描述}} 形式）
def is_llm_placeholder(value: Any) -> bool:
    return isinstance(value, str) and bool(LLM_PLACEHOLDER_RE.match(value))


@dataclass
class AELLMPayload:
    # LLM 必须严格按该结构输出（始终存在）
    out_schema: Dict[str, Any]
    deepth: int
    llm_type: AELLMType = AELLMType.QWEN
    level: AEAiLevel = AEAiLevel.default
    temperature: float = 0.7
    _system: List[str] = field(default_factory=list)
    _context: List[str] = field(default_factory=list)
    _user: str = ""

    def __post_init__(self):
        if not (0.0 <= self.temperature <= 1.0):
            raise ValueError(f"temperature 必须在 0.0 - 1.0 之间，当前值: {self.temperature}")

    def add_system_message(self, content: str, index: Optional[int] = None) -> None:
        """添加 system 消息；index 为空加到队尾，否则插入指定位置。"""
        if index is None:
            self._system.append(content)
        else:
            self._system.insert(index, content)

    def add_context_message(self, content: str, index: Optional[int] = None) -> None:
        """添加 context 消息（背景，作为 system 注入）；index 为空加到队尾，否则插入指定位置。"""
        if index is None:
            self._context.append(content)
        else:
            self._context.insert(index, content)

    def add_user_message(self, content: str) -> None:
        """拼接 user 消息。"""
        self._user = self._user + content if self._user else content

    def get_user_message(self) -> str:
        """返回 user 消息。"""
        return self._user

    @property
    def messages(self) -> List[Dict[str, str]]:
        """组装 messages（system + context + user）。"""
        result = []
        for s in self._system:
            result.append({AE_ROLE: AEConentRole.SYSTEM.value, AE_CONTENT: s})
        for c in self._context:
            result.append({AE_ROLE: AEConentRole.SYSTEM.value, AE_CONTENT: c})
        if self._user:
            result.append({AE_ROLE: AEConentRole.USER.value, AE_CONTENT: self._user})
        return result

    # 沿 out_data 链走到最内层的父节点（node[AE_OUT_DATA] 即只需要生成的内容）
    def _deepest_out_data_node(self, root):
        node = root
        child = None
        while isinstance(node, dict) and AE_OUT_DATA in node:
            child = node[AE_OUT_DATA]
            if isinstance(child, dict) and AE_OUT_DATA in child:
                node = child
            else:
                break
        return node, child if isinstance(child, (dict, list)) else {}

    # filled 的字段名包含 template 的字段名则匹配，替换成 template 字段名；不包含返回 None（错误）
    def _match_and_extract(self, filled, template):
        if isinstance(template, dict):
            if not isinstance(filled, dict):
                return None
            result = {}
            for k, v in template.items():
                matched_key = next((fk for fk in filled if k in fk), None)
                if matched_key is None:
                    return None
                if matched_key != k:
                    logger.warning("fill_content: 字段名替换 %s -> %s", matched_key, k)
                extracted = self._match_and_extract(filled[matched_key], v)
                if extracted is None:
                    return None
                result[k] = extracted
            return result
        if isinstance(template, list):
            if not isinstance(filled, list):
                return None
            if not template:
                return filled
            elem = template[0]
            result = []
            for item in filled:
                extracted = self._match_and_extract(item, elem)
                if extracted is None:
                    return None
                result.append(extracted)
            return result
        return filled

    def to_llm_request_dic(self) -> dict:
        node, content_template = self._deepest_out_data_node(self.out_schema)
        template_json = json.dumps(content_template, ensure_ascii=False, indent=2)
        instruction = (
            "必须以下面的完整 JSON 结构返回。所有键名必须原样保留，逐字符一致，不得省略、不得留空、不得改名。\n"
            "规则：\n"
            "1. {{ 与 }} 以及它们之间的文字只是占位符，输出时将整个占位符替换为对应的实际内容；\n"
            "2. 数组含单个模板元素时，可生成多个同结构元素。\n\n"
            "JSON 结构：\n"
            + template_json
        )
        messages = self.messages.copy()
        user_messages = [m for m in messages if m.get(AE_ROLE) == AEConentRole.USER.value]
        non_user = [m for m in messages if m.get(AE_ROLE) != AEConentRole.USER.value]
        # 返回要求（含 JSON 结构）作为 system message；user message 的内容之后说明必须按 JSON 结构输出并列出结构，没有 user message 时单独作为 user message
        structure = f"必须按下面的 JSON 结构输出：\n{template_json}"
        non_user.append({AE_ROLE: AEConentRole.SYSTEM.value, AE_CONTENT: instruction})
        if user_messages:
            user_messages[-1][AE_CONTENT] = f"{user_messages[-1][AE_CONTENT]}\n\n{structure}"
        else:
            user_messages.append({AE_ROLE: AEConentRole.USER.value, AE_CONTENT: structure})
        # 内部消息的内容字段名为 AE_CONTENT；模型接口规定为 content，发送前在此转换
        messages = [{AE_ROLE: m[AE_ROLE], "content": m[AE_CONTENT]} for m in non_user + user_messages]
        return {
            "messages": messages,
            "llm_type": self.llm_type.value,
            "level": self.level.name,
            "temperature": self.temperature,
        }

    def fill_content(self, filled_content) -> dict:
        import copy
        envelope = copy.deepcopy(self.out_schema)
        node, template = self._deepest_out_data_node(envelope)
        if isinstance(template, dict):
            if isinstance(filled_content, dict):
                matched = self._match_and_extract(filled_content, template)
                if matched is not None:
                    node[AE_OUT_DATA] = matched
                else:
                    logger.warning("fill_content: 字段不匹配（期望含=%s, 实际=%s）", set(template.keys()), set(filled_content.keys()))
                    node[AE_OUT_DATA] = {}
            else:
                if filled_content is None:
                    logger.warning("fill_content: LLM 未返回有效 JSON")
                else:
                    logger.warning("fill_content: 非 dict（类型=%s）", type(filled_content).__name__)
                node[AE_OUT_DATA] = {}
        elif isinstance(template, list):
            if isinstance(filled_content, list):
                matched = self._match_and_extract(filled_content, template)
                if matched is not None:
                    node[AE_OUT_DATA] = matched
                else:
                    logger.warning("fill_content: 数组元素字段不匹配（期望=%s）", set(template[0].keys()) if template and isinstance(template[0], dict) else None)
                    node[AE_OUT_DATA] = []
            else:
                if filled_content is None:
                    logger.warning("fill_content: LLM 未返回有效 JSON")
                else:
                    logger.warning("fill_content: 非 list（类型=%s）", type(filled_content).__name__)
                node[AE_OUT_DATA] = []
        else:
            logger.warning("fill_content: template 类型非法（类型=%s）", type(template).__name__)
            node[AE_OUT_DATA] = {}
        return envelope
