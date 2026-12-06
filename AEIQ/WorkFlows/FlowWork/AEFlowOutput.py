"""
AEFlowOutput - Flow 输出数据。

持有 ident（必传，complete 回程路由用）与 out_schema（输出数据 map，不含 ident）。
"""

# out_schema 内输出数据嵌套层的字段名
AE_OUT_DATA = "out_data"


class AEFlowOutput:
    """Flow 输出数据"""

    def __init__(self, ident: str, out_schema: dict = None, outResult: str = ""):
        self.ident: str = ident
        self.out_schema: dict = out_schema or {}
        self.outResult: str = outResult
