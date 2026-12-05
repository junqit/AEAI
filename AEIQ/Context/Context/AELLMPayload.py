import json
import re
import logging
from dataclasses import dataclass, field
from enum import Enum
from typing import List, Dict, Any, Optional

from common.aellm_enums import AELLMType, AEAiLevel
from Roles.RoleBase.AERoleType import AEConentRole, AE_ROLE
from WorkFlows.FlowWork.AEFlowOutput import AE_OUT_DATA
from WorkFlows.FlowWork.AEFlowInfo import AE_CONTENT

logger = logging.getLogger(__name__)


# LLM 生成占位符：<|描述|>；发送时作模板占位，回包由 LLM 替换
def llm_generate(description: str = "描述信息") -> str:
    return f"<|{description}|>"


# 占位符正则：<|...|> 形式的字符串均为 LLM 占位符
LLM_PLACEHOLDER_RE = re.compile(r"^<\|(.+)\|>$")


# 判断 value 是否为 LLM 占位符（<|描述|> 形式）
def is_llm_placeholder(value: Any) -> bool:
    return isinstance(value, str) and bool(LLM_PLACEHOLDER_RE.match(value))


@dataclass
class AELLMPayload:
    # LLM 必须严格按该结构输出（始终存在）
    out_schema: Dict[str, Any]
    llm_type: AELLMType = AELLMType.QWEN
    level: AEAiLevel = AEAiLevel.default
    deepth: int
    temperature: float = 0.7
    _system: List[str] = field(default_factory=list)
    _context: List[str] = field(default_factory=list)
    _user: List[str] = field(default_factory=list)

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

    def add_user_message(self, content: str, index: Optional[int] = None) -> None:
        """添加 user 消息；index 为空加到队尾，否则插入指定位置。"""
        if index is None:
            self._user.append(content)
        else:
            self._user.insert(index, content)

    @property
    def messages(self) -> List[Dict[str, str]]:
        """组装 messages（system + context + user）。"""
        result = []
        for s in self._system:
            result.append({AE_ROLE: AEConentRole.SYSTEM.value, AE_CONTENT: s})
        for c in self._context:
            result.append({AE_ROLE: AEConentRole.SYSTEM.value, AE_CONTENT: c})
        for u in self._user:
            result.append({AE_ROLE: AEConentRole.USER.value, AE_CONTENT: u})
        return result

    # 取出 out_schema 最内层 llm_out 内容，按 AE_CONTENT 收敛，隐去 ident
    def _extract_content_template(self):
        node = self.out_schema
        content = node
        while isinstance(node, dict) and AE_OUT_DATA in node:
            child = node[AE_OUT_DATA]
            if isinstance(child, dict) and AE_OUT_DATA in child:
                node = child
            else:
                content = child
                break
        if isinstance(content, dict) and AE_CONTENT in content:
            return {AE_CONTENT: content[AE_CONTENT]}
        return content

    def to_llm_request_dic(self) -> dict:
        # 两步流程·第一步：仅把「内容模板」（含占位符、无 ident）发给 LLM，让其填充 / 展开
        content_template = self._extract_content_template()
        template_json = json.dumps(content_template, ensure_ascii=False, indent=2)
        instruction = (
            "请按以下完整结构输出合法 JSON，不要输出任何 JSON 之外的文字或解释，结构如下：\n"
            + template_json
            + "\n\n规则："
            "\n1. 必须返回上述完整 JSON，包含所有字段；"
            "\n2. 只可替换 <|描述|> 占位符的内容，不可修改、删除、新增占位符以外的任何字段名或结构；"
            "\n3. 若某数组只含一个模板元素，可按需生成多个同结构元素（仅限该数组内，不得生成模板未定义的字段或动作）；"
            "\n4. 字符串值内若包含双引号须转义为 \\\"；反斜杠须转义为 \\\\"
            "（正则、文件路径、转义序列等中的反斜杠都要双重转义，例如正则 \\d 在 JSON 中写作 \\\\d）；"
            "字符串内的真实换行用 \\n 表示，不得出现裸换行或非法 \\escape。"
        )
        messages = [{AE_ROLE: AEConentRole.SYSTEM.value, AE_CONTENT: instruction}] + self.messages
        return {
            "messages": messages,
            "llm_type": self.llm_type.value,
            "level": self.level.name,
            "temperature": self.temperature,
        }

    # 两步流程·第二步：把 LLM 生成内容回填到信封，含 ident 逐字保留
    def fill_content(self, filled_content) -> dict:
        import copy
        envelope = copy.deepcopy(self.out_schema)
        node = envelope
        while isinstance(node, dict) and AE_OUT_DATA in node:
            child = node[AE_OUT_DATA]
            if isinstance(child, dict) and AE_OUT_DATA in child:
                node = child
            else:
                if isinstance(child, dict) and AE_CONTENT in child:
                    if isinstance(filled_content, dict) and AE_CONTENT in filled_content:
                        child[AE_CONTENT] = filled_content[AE_CONTENT]
                    else:
                        child[AE_CONTENT] = filled_content
                else:
                    node[AE_OUT_DATA] = filled_content
                break
        return envelope
