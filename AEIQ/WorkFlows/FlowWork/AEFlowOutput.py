"""
AEFlowOutput - Flow 输出数据。

持有 ident（必传，complete 回程路由目标）、source_ident（返回本 output 的 flow 标识，
由 flow 在 flow_complete 时回填，区别于 ident 路由目标）与 out_schema（输出数据 map，不含 ident）。
"""
from enum import Enum

# out_schema 内输出数据嵌套层的字段名
AE_OUT_DATA = "out_data"


class AEFlowCompleteResult(str, Enum):
    """flow 完成状态。"""
    success = "success"
    error = "error"


class AEFlowOutput:
    """Flow 输出数据"""

    def __init__(self, ident: str, out_schema: dict = None, outResult: str = "", source_ident: str = "",
                 result: AEFlowCompleteResult = AEFlowCompleteResult.success):
        self._ident: str = ident
        self._source_ident: str = source_ident
        self._out_schema: dict = out_schema or {}
        self._out_result: str = outResult
        self._result: AEFlowCompleteResult = result

    @property
    def ident(self) -> str:
        return self._ident

    @property
    def source_ident(self) -> str:
        return self._source_ident

    @source_ident.setter
    def source_ident(self, value: str) -> None:
        self._source_ident = value

    @property
    def out_schema(self) -> dict:
        return self._out_schema

    @out_schema.setter
    def out_schema(self, value: dict) -> None:
        self._out_schema = value

    @property
    def outResult(self) -> str:
        return self._out_result

    @outResult.setter
    def outResult(self, value: str) -> None:
        self._out_result = value

    @property
    def result(self) -> AEFlowCompleteResult:
        return self._result

    @result.setter
    def result(self, value: AEFlowCompleteResult) -> None:
        self._result = value
