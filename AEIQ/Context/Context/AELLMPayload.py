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
        return content

    def to_llm_request_dic(self) -> dict:
        # 两步流程·第一步：仅把「内容模板」（含占位符、无 ident）发给 LLM，让其填充 / 展开
        content_template = self._extract_content_template()
        template_json = json.dumps(content_template, ensure_ascii=False, indent=2)
        instruction = (
            "以 JSON 格式返回数据：\n"
            + template_json
            + "\n\n规则："
            "\n1. 返回上述完整 JSON 结构，包含所有字段；"
            "\n2. 替换 <|描述|> 占位符为实际内容，去掉 <| 和 |> 标记，字段名与结构保持不变；"
            "\n3. 数组含单个模板元素时，可生成多个同结构元素，仅限该数组内。"
        )
        messages = self.messages.copy()
        user_messages = [m for m in messages if m.get(AE_ROLE) == AEConentRole.USER.value]
        non_user = [m for m in messages if m.get(AE_ROLE) != AEConentRole.USER.value]
        non_user.append({AE_ROLE: AEConentRole.SYSTEM.value, AE_CONTENT: instruction})
        messages = non_user + user_messages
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
                    if isinstance(filled_content, dict):
                        child.update(filled_content)
                    else:
                        child[AE_CONTENT] = filled_content
                elif isinstance(child, dict) and isinstance(filled_content, dict) and AE_CONTENT in filled_content:
                    # LLM 未按结构返回（回退为 {content: 原文}），模板无 content 字段：
                    # 把原文填入模板第一个占位符字段，其余占位符置空
                    raw = filled_content[AE_CONTENT]
                    filled = False
                    for k, v in child.items():
                        if isinstance(v, str) and v.strip().startswith("<|") and v.strip().endswith("|>"):
                            if not filled:
                                child[k] = raw
                                filled = True
                            else:
                                child[k] = ""
                else:
                    node[AE_OUT_DATA] = filled_content
                # 占位符值置空（LLM 未填的字段不原样返回）
                target = child if isinstance(child, dict) else node.get(AE_OUT_DATA)
                if isinstance(target, dict):
                    for k, v in target.items():
                        if isinstance(v, str) and v.strip().startswith("<|") and v.strip().endswith("|>"):
                            target[k] = ""
                break
        return envelope
