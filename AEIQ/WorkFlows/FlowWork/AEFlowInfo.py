"""
AEFlowInfo - Flow 元信息基类，持有 ident / input / output / status。

本类只管工作流元信息与流转所需的结构（generateFlowOutput）。

ident 可传入（默认空字符串，为空时内部生成 uuid），以便与 flowOutput.out_schema.ident 对齐；
output（AEFlowOutput，本 flow 输出结构）创建时必传，规范结构为
{"ident": <回程路由目标 ident>, "reply": <输出占位>}：子 flow 填父 flow.ident（路由回父 flow），
根 flow 留空则内部回填为自身 ident。input（AEFlowInput）可在创建时传入（默认 None），未传时由 on_flow_start 设置。
"""
import uuid
from typing import Optional, Union

from .AEFlowInput import AEFlowInput, AEFlowStatus
from .AEFlowOutput import AEFlowOutput, AE_OUT_DATA
from Tools.Excutor.AERuntimeExcutor import AEFunctional, AERuntimeExcutor


# out_schema / 路由信封内 ident 字段名
AE_IDENT = "ident"

# out_schema / 路由信封内 title 字段名（字段常量保留，信封不再写入）
AE_TITLE = "title"

# out_schema / 路由信封内 responsibility 字段名
AE_RESPONSIBILITY = "responsibility"

# 输出数据内默认 answer 字段名
AE_CONTENT = "content"

# 约束字段名
AE_CONSTRAINT = "constraint"

# 目标字段名（LLM 生成目标类请求的结果 key，按业务含义命名）
AE_TARGET = "target"

# 输出数据内「需要提问者确认的信息」字段名
AE_CONFIRM = "confirm"

# out_schema 内功能性调用唯一标识字段名（每次 generateFlowOutput 随机生成）
AE_funcationkey = "excutor"

# flow 默认深度（根 flow）；子 flow = 父 deepth + 1（见 AEFlowDelegate.add_flow）
DEFAULT_DEEPTH = 1


class AEFlowInfo:
    """Flow 元信息：标识、输入/输出数据与执行状态。"""

    # Flow 元信息初始化。
    # flowOutput: 本 flow 输出结构（AEFlowOutput），创建时必传；其 out_schema 经
    #   generateFlowOutput(complete) 作为输出数据交上层填充，回程按其中的 ident 路由。
    # ident: flow 标识；默认空字符串，为空时内部生成短 ident。外部可显式传入以便与
    #   flowOutput.out_schema.ident 对齐（如根 flow 需 complete 回程路由到自身）。
    #   子 flow 应显式填父 flow.ident 以便 complete 结果路由回父 flow。
    # flowInput: flow 输入数据（AEFlowInput），默认可不传（None）；传入则作为 self.input 初始值，
    #   未传时仍由 on_flow_start 设置。命名沿用 on_flow_start 的 flowInput 约定。
    def __init__(self, flowOutput: AEFlowOutput, ident: str = "", flowInput: Optional[AEFlowInput] = None):
        if not ident:
            ident = uuid.uuid4().hex
        super().__init__()
        self._ident: str = ident

        self.output: AEFlowOutput = flowOutput

        self.input: Optional[AEFlowInput] = flowInput

        self.status: AEFlowStatus = AEFlowStatus.default

        self.deepth: int = DEFAULT_DEEPTH
        self.group_ident: str = ""

        # 运行时执行器：注册功能性方法、按 funcationkey 路由回包到对应方法（generateFlowOutput 依赖）
        self.excutor: AERuntimeExcutor = AERuntimeExcutor()

    @property
    def ident(self) -> str:
        # flow 标识（只读）
        return self._ident

    # 生成 out_schema（AELLMPayload 的输出模板），结构为 {ident, funcationkey, out_data}。
    # functional: 功能性方法名，直接用于注册临时处理方法；回包由 flow_receive_response 按 AE_funcationkey 路由到对应方法。
    # out_data: LLM 要填充的模板，只含 key、结构与占位符，值的含义在 User 信息中说明；可为 dict、list 或 str。
    #   不传时使用 flow 自身 out_schema 中 AE_OUT_DATA 对应的模板。
    def generateFlowOutput(self, functional: AEFunctional, out_data: Optional[Union[dict, list, str]] = None) -> dict:
        if out_data is None:
            out_data = self.output.out_schema[AE_OUT_DATA]
        elif not isinstance(out_data, (dict, list, str)):
            raise TypeError(f"out_data 须为 dict、list 或 str，实际为 {type(out_data).__name__}")
        funcationkey = self.registerFunctional(functional)
        return {
            AE_IDENT: self.ident,
            AE_funcationkey: funcationkey,
            AE_OUT_DATA: out_data,
        }

    # 注册临时功能性方法，返回随机 funcident（回包按 funcident 路由到 method）
    def registerFunctional(self, method: AEFunctional) -> str:
        funcident = uuid.uuid4().hex
        self.excutor.add_temporary(funcident, method, self)
        return funcident
