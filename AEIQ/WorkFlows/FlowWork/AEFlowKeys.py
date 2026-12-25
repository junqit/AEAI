"""
AEFlowKeys - Flow 输出结构与路由信封中使用的字段名。

AEIQ 中各处都从这里引用这些字段名，不在代码里直接写。
"""

# 路由信封内 ident 字段名
AE_IDENT = "ident"

# 信封内功能性调用唯一标识的字段名，每次 generateFlowOutput 随机生成
AE_funcationkey = "excutor"

# title 字段名
AE_TITLE = "title"

# responsibility 字段名
AE_RESPONSIBILITY = "responsibility"

# content 字段名
AE_CONTENT = "content"

# 约束字段名
AE_CONSTRAINT = "constraint"

# 目标字段名，用于 LLM 生成目标类请求的结果
AE_TARGET = "target"
