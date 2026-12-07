import uuid
import hashlib
import json
import logging
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from typing import Dict, Optional, TYPE_CHECKING

from Network.Core import AENetReq, AENetRsp
from Network.Core.AENetReq import AENetCont, AENetQues, AENetReqInfo
from Network.Core.AENetRsp import AENetRspCode
from Roles.AEOrchestrator import AEOrchestrator
from WorkFlows.FlowWork.AEFlowInfo import AE_IDENT, AE_CONTENT
from WorkFlows.FlowWork.AEFlowInput import AEFlowInput
from WorkFlows.FlowWork.AEFlowOutput import AEFlowOutput, AE_OUT_DATA
from .AEContextType import AEContextType

logger = logging.getLogger(__name__)

if TYPE_CHECKING:
    from .AEContextDelegate import AEContextDelegate
    from .AELLMPayload import AELLMPayload


class AEBaseContext:

    def __init__(self, context_type: AEContextType, space: str = ""):
        self.ident: str = self._generate_ident(context_type, space)
        self.space: str = space
        self.context_type: AEContextType = context_type
        self.delegate: Optional['AEContextDelegate'] = None
        self._chat_map: Dict[str, AEOrchestrator] = {}
        # 并行队列：独立线程池管理 chat flow 执行
        self._executor = ThreadPoolExecutor(max_workers=4, thread_name_prefix="chat-flow")

    # ==================== 私有方法 ====================

    # chat 清理时把 flow 树存为 JSON
    @staticmethod
    def _save_chat_tree(chat) -> None:
        tree = chat.flow_complete_info()
        out_dir = Path(__file__).parent.parent.parent / "ChatTrees"
        out_dir.mkdir(parents=True, exist_ok=True)
        out_path = out_dir / f"{chat.ident}.json"
        with open(out_path, "w", encoding="utf-8") as f:
            json.dump(tree, f, ensure_ascii=False, indent=2)
        logger.info("[Context] chat flow 树已存储: %s", out_path)

    @staticmethod
    def _generate_ident(context_type: AEContextType, space: str = "") -> str:
        if context_type == AEContextType.workspace:
            return hashlib.md5(space.encode()).hexdigest()
        if context_type == AEContextType.directory:
            return hashlib.md5(b"directory").hexdigest()
        if context_type == AEContextType.permission:
            return hashlib.md5(b"permission").hexdigest()
        return uuid.uuid4().hex

    # ==================== 公开方法 ====================

    def set_delegate(self, delegate: 'AEContextDelegate') -> None:
        self.delegate = delegate

    def context_config(self) -> Dict[str, str]:
        return {AE_IDENT: self.ident, "space": self.space, "type": self.context_type.value}

    # 接收 LLM 回复数据
    def receive_llm_response(self, data: dict) -> None:
        pass

    # 创建执行器并提交到并行队列执行
    def receive_chat(self, question: AENetQues, req: AENetReqInfo) -> None:
        if question is None:
            logger.error("[Context] 收到的 AENetQues 为空，忽略")
            return
        from .AELLMPayload import llm_generate
        chat_ident = uuid.uuid4().hex
        chat = AEOrchestrator(
            ident=chat_ident,
            flowOutput=AEFlowOutput(ident=chat_ident, out_schema={AE_CONTENT: llm_generate("对用户的回复")}),
        )
        chat.req = req
        chat.set_delegate(self)
        self._chat_map[chat.ident] = chat
        logger.info("[Context] receive_chat: %s", question.content or "")
        flow_input = AEFlowInput(content=question.content or "", ident=chat_ident)
        self._executor.submit(chat.on_flow_start, flow_input)

    # ==================== 协议实现 ====================

    # 收到完成的 flow 输出后转为 reply 发送响应
    def receive_flow_complete(self, flowOutput: AEFlowOutput) -> bool:
        logger.info("[Context] receive_flow_complete 入口: flowOutput.ident=%s source_ident=%s",
                    flowOutput.ident, getattr(flowOutput, "source_ident", None))
        chat = self._chat_map.get(flowOutput.ident)
        if chat is None:
            logger.warning("[Context] complete 但 _chat_map 未找到 chat(ident=%s)", flowOutput.ident)
            return False
        # chat 清理前，把 flow 树存档
        self._save_chat_tree(chat)
        self._chat_map.pop(flowOutput.ident, None)
        reply = flowOutput.outResult or ""
        logger.info("[Context] chat 完成: %s", reply[:100])
        rsp = AENetRsp(
            code=AENetRspCode.success,
            cont=AENetCont(type=self.context_type.value, ident=self.ident, space=self.space),
            req=chat.req,
            rsp={"reply": reply},
        )
        self.send_response(rsp)
        return True

    # 添加子 flow（Context 不管理子 flow，返回 False）
    def add_flow(self, flow) -> bool:
        return False

    # 转发 LLM 请求，用 context.ident 包装 out_schema
    def flow_send_request(self, payload: "AELLMPayload") -> None:
        payload.out_schema = {AE_IDENT: self.ident, "type": self.context_type.value, AE_OUT_DATA: payload.out_schema}
        self.send_llm_request(payload)

    # ==================== delegate 转发 ====================

    def send_request(self, request: AENetReq) -> None:
        if not self.delegate:
            raise ValueError("Context delegate is not set")
        self.delegate.send_request(request)

    def send_response(self, response: AENetRsp) -> None:
        if not self.delegate:
            raise ValueError("Context delegate is not set")
        self.delegate.send_response(response)

    def send_llm_request(self, payload) -> None:
        if not self.delegate:
            raise ValueError("Context delegate is not set")
        self.delegate.send_llm_request(payload)
