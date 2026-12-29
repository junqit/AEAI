import json
import logging
from dataclasses import dataclass, field
from typing import List, Dict, Any, Optional, Tuple

from common.AELLMEnums import AELLMType
from common.AELLMEnums import AELLMDataType, AELLMInputType, AELLMOutputFormat
from common.AELLMKeys import AE_INPUT_FORMAT, AE_LLM_TYPE, AE_MESSAGES, AE_OUTPUT_FORMAT, AE_TEMPERATURE
from Roles.RoleBase.AERoleType import AEConentRole, AE_ROLE
from WorkFlows.FlowWork.AEFlowOutput import AE_OUT_DATA
from WorkFlows.FlowWork.AEFlowKeys import AE_CONTENT
logger = logging.getLogger(__name__)


# 多条 user 消息合并为一条时的分隔符
USER_MESSAGE_SEPARATOR = "\n\n"

# 占位符的首尾标记，中间为数据类型在枚举中的值
_PLACEHOLDER_START = "{{LLM填写:"
_PLACEHOLDER_END = "}}"


# 生成 LLM 占位符，如 {{LLM填写:整数}}：标明该值由 LLM 填写及其数据类型。
# out_data 中每个值的位置只放占位符，值的含义在 User 信息中说明
def llm_placeholder(data_type: AELLMDataType) -> str:
    return f"{_PLACEHOLDER_START}{data_type.value}{_PLACEHOLDER_END}"


# 判断 value 是否为 LLM 占位符：只看是否为 {{LLM填写:…}} 的形式，不判断其中的数据类型
def is_llm_placeholder(value: Any) -> bool:
    return isinstance(value, str) and value.startswith(_PLACEHOLDER_START) and value.endswith(_PLACEHOLDER_END)


# 递归判断 dict / list 中是否仍有值未被替换（仍为 LLM 占位符）
def has_llm_placeholder(value: Any) -> bool:
    if isinstance(value, dict):
        return any(has_llm_placeholder(v) for v in value.values())
    if isinstance(value, list):
        return any(has_llm_placeholder(v) for v in value)
    return is_llm_placeholder(value)


# 回包类型不符合模板时的失败原因
def _reply_error(filled, expected: str) -> str:
    if filled is None:
        return "LLM 未返回内容"
    return f"回包不是{expected}，实际类型 {type(filled).__name__}"


# 模板要求的字段名：dict 模板为各字段，list 模板为元素的字段
def _template_keys(template) -> list:
    if isinstance(template, dict):
        return sorted(template.keys())
    return sorted(template[0].keys()) if template and isinstance(template[0], dict) else []


@dataclass
class AELLMPayload:
    # ==================== 输出结构 ====================
    # LLM 按该结构输出，始终存在
    out_schema: Dict[str, Any]

    # ==================== 任务与流程 ====================
    # flow 的层级：根 flow 为 1，子 flow 为父 flow 的层级加 1
    deepth: int

    # ==================== LLM 请求参数 ====================
    llm_type: Optional[AELLMType] = None
    temperature: float = 0.7
    # 请求的格式：文字、图片或视频
    input_format: AELLMInputType = AELLMInputType.text
    # 输出的格式：文字、图片或视频
    output_format: AELLMOutputFormat = AELLMOutputFormat.text

    # ==================== 消息内容 ====================
    _system: List[str] = field(default_factory=list)
    # user 消息；发送时合并为一条，避免出现连续的 user 消息
    _user: List[str] = field(default_factory=list)
    # 目标任务列表
    _target_tasks: List[str] = field(default_factory=list)

    # ==================== 背景信息 ====================
    # 请求的背景，发送时作为 system 消息注入
    _context: List[str] = field(default_factory=list)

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
        """添加 user 消息。"""
        self._user.append(content)

    def get_user_message(self) -> str:
        """返回全部 user 消息合并后的文本，多条之间以空行分隔。"""
        return USER_MESSAGE_SEPARATOR.join(self._user)

    def add_target_task(self, content: str, index: Optional[int] = None) -> None:
        """添加一个目标任务；index 为空加到队尾，否则插入指定位置。"""
        if index is None:
            self._target_tasks.append(content)
        else:
            self._target_tasks.insert(index, content)

    def get_target_tasks(self) -> List[str]:
        """返回全部目标任务。"""
        return self._target_tasks

    @property
    def llm_messages(self) -> List[Dict[str, str]]:
        """组装发给 LLM 的消息列表：system、context、目标任务每条各为一条 system 消息，user 合并为一条 user 消息。"""
        result = []
        for s in self._system:
            result.append({AE_ROLE: AEConentRole.SYSTEM.value, AE_CONTENT: s})
        for c in self._context:
            result.append({AE_ROLE: AEConentRole.SYSTEM.value, AE_CONTENT: c})
        for task in self._target_tasks:
            result.append({AE_ROLE: AEConentRole.SYSTEM.value, AE_CONTENT: task})
        user = self.get_user_message()
        if user:
            result.append({AE_ROLE: AEConentRole.USER.value, AE_CONTENT: user})
        return result

    # 沿 out_data 链走到最内层的父节点（node[AE_OUT_DATA] 即只需要生成的内容：dict / list / str，其他类型视为空 dict）
    def _deepest_out_data_node(self, root):
        node = root
        child = None
        while isinstance(node, dict) and AE_OUT_DATA in node:
            child = node[AE_OUT_DATA]
            if isinstance(child, dict) and AE_OUT_DATA in child:
                node = child
            else:
                break
        return node, child if isinstance(child, (dict, list, str)) else {}

    # filled 的字段名与 template 的字段名一致时匹配；没有同名字段时，字段名包含 template 的字段名也算匹配，并替换成 template 字段名；
    # 都找不到返回 None（错误）
    def _match_and_extract(self, filled, template):
        if isinstance(template, dict):
            if not isinstance(filled, dict):
                return None
            result = {}
            for k, v in template.items():
                matched_key = k if k in filled else next((fk for fk in filled if k in fk), None)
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

    # 按最内层 out_data 的类型组装 instruction：dict / list 用 JSON 结构指令，str 用文本结构指令
    def to_llm_request_dic(self) -> dict:
        _, content_template = self._deepest_out_data_node(self.out_schema)
        if isinstance(content_template, str):
            instruction = (
                "返回内容为下面结构填写后的结果。\n"
                "规则：\n"
                "1. {{LLM填写:类型}} 是待填写的值，替换为符合所标注类型的实际内容，填写依据是用户消息中的说明。\n"
                "2. 输出只有填写后的内容，不得保留标记或输出其他文字。\n\n"
                "结构：\n"
                + content_template
            )
        else:
            template_json = json.dumps(content_template, ensure_ascii=False, indent=2)
            instruction = (
                "返回内容为下面 JSON 结构填写后的结果。\n"
                "规则：\n"
                "1. 每个 {{LLM填写:类型}} 是待填写的值，替换为符合所标注类型的实际内容，填写依据是用户消息中对该字段的说明。\n"
                "2. 每个标记都必须替换为实际值，不得保留标记、留空或使用 null。\n"
                "3. 键名、字段数量、大小写必须与结构逐字符一致。\n"
                "4. 输出必须是合法 JSON，JSON 之外不得有任何文字。\n"
                "5. 结构中数组的单个模板元素，对应结果中一个或多个同结构的元素。\n\n"
                "JSON 结构：\n"
                + template_json
            )
        messages = self.llm_messages.copy()
        user_messages = [m for m in messages if m.get(AE_ROLE) == AEConentRole.USER.value]
        non_user = [m for m in messages if m.get(AE_ROLE) != AEConentRole.USER.value]
        non_user.append({AE_ROLE: AEConentRole.SYSTEM.value, AE_CONTENT: instruction})
        messages = non_user + user_messages
        return {
            AE_MESSAGES: messages,
            AE_INPUT_FORMAT: self.input_format.value,
            AE_LLM_TYPE: self.llm_type.value if self.llm_type else None,
            AE_OUTPUT_FORMAT: self.output_format.value,
            AE_TEMPERATURE: self.temperature,
        }

    # 回填 LLM 回包：先校验回包与模板是否完整匹配，全部通过才写入 out_data，此时返回的原因为空字符串；
    # 未通过时 out_data 写为空容器或空字符串，并返回未通过的原因
    def fill_content(self, filled_content) -> Tuple[dict, str]:
        import copy
        envelope = copy.deepcopy(self.out_schema)
        node, template = self._deepest_out_data_node(envelope)
        if isinstance(template, dict):
            node[AE_OUT_DATA], error = self._fill_container(filled_content, template, {}, "JSON 对象")
        elif isinstance(template, list):
            node[AE_OUT_DATA], error = self._fill_container(filled_content, template, [], "JSON 数组")
        elif isinstance(template, str):
            node[AE_OUT_DATA], error = self._fill_text(filled_content)
        else:
            logger.warning("fill_content: template 类型非法（类型=%s）", type(template).__name__)
            node[AE_OUT_DATA] = {}
            error = f"模板类型不支持，类型 {type(template).__name__}"
        return envelope, error

    # dict / list 模板回填：先按字段名匹配，再确认没有值仍是占位符；未通过时返回空容器与原因
    def _fill_container(self, filled, template, empty, expected: str):
        if not isinstance(filled, type(template)):
            reason = _reply_error(filled, expected)
            logger.warning("fill_content: %s", reason)
            return empty, reason
        matched = self._match_and_extract(filled, template)
        if matched is None:
            logger.warning("fill_content: 字段不匹配（期望包含=%s）", _template_keys(template))
            return empty, f"回包缺少字段或字段名不匹配，期望包含 {_template_keys(template)}"
        if has_llm_placeholder(matched):
            logger.warning("fill_content: 占位符未被替换，回包作废")
            return empty, "占位符未被替换"
        return matched, ""

    # string 模板回填：文本原样写入，数字、布尔等标量转为字符串；未通过时返回空字符串与原因
    @staticmethod
    def _fill_text(filled):
        if is_llm_placeholder(filled):
            logger.warning("fill_content: 占位符未被替换，回包作废")
            return "", "占位符未被替换"
        if isinstance(filled, str):
            if not filled.strip():
                return "", "返回内容为空"
            return filled, ""
        if isinstance(filled, (dict, list)) or filled is None:
            reason = _reply_error(filled, "文本")
            logger.warning("fill_content: %s", reason)
            return "", reason
        return str(filled), ""
