"""
闲鱼 AI Agent（LangChain 版本）

架构对比：
  原版：手写 Agent 基类 + 继承 + 手动路由
  新版：LangChain ChatModel + PromptTemplate + RunnableSequence

学习点：
  - ChatOpenAI 是 LangChain 的 OpenAI 兼容客户端
  - RunnableSequence（管道符 |）是 LangChain 的核心抽象
  - 温度动态控制策略（议价越激烈，温度越高）
  - 安全过滤作为后处理步骤
  - tenacity 自动重试机制（LLM 调用失败时）
"""
import re
from typing import Optional

from langchain_openai import ChatOpenAI
from langchain_core.output_parsers import StrOutputParser
from langchain_core.runnables import RunnablePassthrough
from loguru import logger
from tenacity import retry, stop_after_attempt, wait_exponential, retry_if_exception_type

from agents.prompts import CLASSIFY_PROMPT, PRICE_PROMPT, TECH_PROMPT, DEFAULT_PROMPT
from core.config import settings
from rag.vector_store import VectorStore


# tenacity 重试配置：最多重试 3 次，指数退避（1s → 2s → 4s）
_RETRY = retry(
    stop=stop_after_attempt(3),
    wait=wait_exponential(multiplier=1, min=1, max=10),
    retry=retry_if_exception_type(Exception),
    reraise=True,
)


def _llm_should_retry(exception: Exception) -> bool:
    """判断是否应该重试 LLM 调用（排除不可恢复的错误）"""
    # 常见可重试错误：超时、限流、服务不可用
    retryable = ("timeout", "rate limit", "server error", "service unavailable", "connection")
    msg = str(exception).lower()
    return any(keyword in msg for keyword in retryable)


class IntentRouter:
    """
    意图路由器（混合策略）

    学习点：
      - 关键词 + 正则做快速匹配（低延迟、低成本）
      - LLM 做兜底分类（高精度）
      - 这种混合模式在生产环境中非常常见
    """

    # 关键词规则
    RULES = {
        "tech": {
            "keywords": ["参数", "规格", "型号", "连接", "对比", "支持", "兼容", "内存", "功率"],
            "patterns": [r"和.+比", r"\d+[wWgG]"],
        },
        "price": {
            "keywords": ["便宜", "价", "砍价", "少点", "优惠", "折扣", "元", "块"],
            "patterns": [r"\d+元", r"能少\d+", r"\d+块"],
        },
    }

    def __init__(self, llm: ChatOpenAI):
        self.llm = llm
        self.classify_chain = CLASSIFY_PROMPT | self.llm | StrOutputParser()

    async def detect(self, user_msg: str, item_desc: str, context: str) -> str:
        """
        三级路由策略：
          1. 关键词快速匹配
          2. 正则匹配
          3. LLM 兜底分类（带自动重试）
        """
        text_clean = re.sub(r"[^\w\u4e00-\u9fa5]", "", user_msg)

        # 1. 关键词匹配（优先级：tech > price）
        for intent in ["tech", "price"]:
            if any(kw in text_clean for kw in self.RULES[intent]["keywords"]):
                return intent

        # 2. 正则匹配
        for intent in ["tech", "price"]:
            for pattern in self.RULES[intent]["patterns"]:
                if re.search(pattern, text_clean):
                    return intent

        # 3. LLM 兜底（带重试）
        return await self._classify_with_retry(user_msg, item_desc, context)

    @_RETRY
    async def _classify_with_retry(self, user_msg: str, item_desc: str, context: str) -> str:
        """LLM 分类（含自动重试）"""
        result = await self.classify_chain.ainvoke({
            "user_msg": user_msg,
            "item_desc": item_desc,
            "context": context,
        })
        intent = result.strip().lower()
        if intent in ("price", "tech", "default", "no_reply"):
            return intent
        logger.warning(f"LLM 分类返回未知意图: {intent}，降级为 default")
        return "default"


class XianyuAgent:
    """
    闲鱼 AI Agent（LangChain 版本）

    学习点：
      - 组合模式：Router + Chains + VectorStore + SafetyFilter
      - 温度动态调节（议价轮次越高，态度越坚定）
      - RAG 上下文注入（仅技术 Agent）
      - tenacity 自动重试（所有 LLM 调用）
    """

    # 安全过滤词库
    BLOCKED_PHRASES = ["微信", "QQ", "支付宝", "银行卡", "线下"]

    def __init__(self, vector_store: Optional[VectorStore] = None):
        # 基础 LLM（默认温度）
        self.llm = ChatOpenAI(
            model=settings.MODEL_NAME,
            api_key=settings.API_KEY,
            base_url=settings.MODEL_BASE_URL,
            temperature=0.4,
            max_tokens=500,
            top_p=0.8,
            request_timeout=30,  # LLM 调用超时（秒）
        )

        # 路由器
        self.router = IntentRouter(self.llm)

        # RAG 向量存储
        self.vector_store = vector_store

        # 构建各 Agent 的 Chain
        self._build_chains()

        logger.info("XianyuAgent 初始化完成")

    def _build_chains(self):
        """
        构建 LangChain 处理链

        学习点：
          - RunnableSequence（|）是 LangChain 的核心模式
          - 每个 Chain = PromptTemplate | LLM | OutputParser
          - Chain 是惰性求值的，构建时不执行
        """
        parser = StrOutputParser()

        # 议价 Chain（温度动态，运行时调整）
        self.price_chain = PRICE_PROMPT | self.llm | parser

        # 技术 Chain（温度固定 0.4）
        self.tech_chain = TECH_PROMPT | self.llm | parser

        # 默认 Chain（温度 0.7，更有创造性）
        self.default_chain = DEFAULT_PROMPT | self._create_llm(temperature=0.7) | parser

    def _create_llm(self, temperature: float) -> ChatOpenAI:
        """创建指定温度的 LLM 实例"""
        return ChatOpenAI(
            model=settings.MODEL_NAME,
            api_key=settings.API_KEY,
            base_url=settings.MODEL_BASE_URL,
            temperature=temperature,
            max_tokens=500,
            top_p=0.8,
            request_timeout=30,
        )

    async def generate_reply(
        self,
        user_msg: str,
        item_desc: str,
        context: list[dict],
        bargain_count: int = 0,
        item_id: str = "",
    ) -> str:
        """
        生成回复主流程

        流程：
          1. 格式化对话历史
          2. 意图路由
          3. 根据意图选择 Chain
          4. 注入 RAG 上下文（技术类）
          5. 生成回复
          6. 安全过滤
        """
        # 格式化历史
        formatted_context = self._format_history(context)

        # 意图路由
        intent = await self.router.detect(user_msg, item_desc, formatted_context)

        if intent == "no_reply":
            logger.info("意图: no_reply — 无需回复")
            return "-"

        logger.info(f"意图: {intent}")

        # 根据意图调用对应 Chain（带重试）
        try:
            if intent == "price":
                reply = await self._handle_price(user_msg, item_desc, formatted_context, bargain_count)
            elif intent == "tech":
                reply = await self._handle_tech(user_msg, item_desc, formatted_context, item_id)
            else:
                reply = await self._handle_default(user_msg, item_desc, formatted_context)
        except Exception as e:
            logger.error(f"LLM 调用失败（已重试）: {e}")
            return "-"

        # 安全过滤
        return self._safe_filter(reply)

    @_RETRY
    async def _handle_price(self, user_msg: str, item_desc: str, context: str, bargain_count: int) -> str:
        """
        处理议价请求

        学习点：
          - 动态温度：议价轮次越高，温度越高（回复更坚定）
          - 运行时修改 LLM 参数
        """
        # 动态温度策略：0.3 + 0.15 * 议价次数，上限 0.9
        dynamic_temp = min(0.3 + bargain_count * 0.15, 0.9)
        dynamic_llm = self._create_llm(temperature=dynamic_temp)
        chain = PRICE_PROMPT | dynamic_llm | StrOutputParser()

        result = await chain.ainvoke({
            "user_msg": user_msg,
            "item_desc": item_desc,
            "context": context,
            "bargain_count": bargain_count,
        })
        return result

    @_RETRY
    async def _handle_tech(self, user_msg: str, item_desc: str, context: str, item_id: str) -> str:
        """
        处理技术咨询

        学习点：
          - RAG 上下文注入：检索相关文档，拼接到 system prompt
          - 有 RAG 就用 RAG，没有就降级为空字符串
        """
        rag_context = ""
        if self.vector_store and item_id:
            retrieved = await self.vector_store.search(user_msg, item_id=item_id)
            if retrieved:
                rag_context = "▲参考资料：\n" + "\n".join(retrieved)

        result = await self.tech_chain.ainvoke({
            "user_msg": user_msg,
            "item_desc": item_desc,
            "context": context,
            "rag_context": rag_context,
        })
        return result

    @_RETRY
    async def _handle_default(self, user_msg: str, item_desc: str, context: str) -> str:
        """处理默认/通用请求"""
        result = await self.default_chain.ainvoke({
            "user_msg": user_msg,
            "item_desc": item_desc,
            "context": context,
        })
        return result

    def _format_history(self, context: list[dict]) -> str:
        """格式化对话历史为文本"""
        user_assistant = [msg for msg in context if msg["role"] in ("user", "assistant")]
        return "\n".join(f"{msg['role']}: {msg['content']}" for msg in user_assistant)

    def _safe_filter(self, text: str) -> str:
        """安全过滤：阻止敏感信息泄露"""
        if any(phrase in text for phrase in self.BLOCKED_PHRASES):
            return "[安全提醒]请通过平台沟通"
        return text
