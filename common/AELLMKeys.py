"""
AE LLM 请求字段名。

AEIQ 组装请求、LLM 服务解析请求时共用这些字段名，两边都从这里引用，不在代码里直接写字段名。
"""

# 对话消息列表，每条消息含 role 与 content
AE_MESSAGES = "messages"

# 使用的 LLM 类型，取值为 AELLMType 的值
AE_LLM_TYPE = "llm_type"

# 采样温度
AE_TEMPERATURE = "temperature"
