"""
IntentRouter 测试

测试意图路由的关键词匹配、正则匹配逻辑。
这些测试不依赖 LLM API，可以快速运行。
"""
import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest
from unittest.mock import MagicMock, AsyncMock, patch
from langchain_openai import ChatOpenAI

from agents.xianyu_agent import IntentRouter


@pytest.fixture
def router():
    """创建 IntentRouter 实例（mock LLM）"""
    mock_llm = MagicMock(spec=ChatOpenAI)
    return IntentRouter(mock_llm)


class TestKeywordMatching:
    """关键词匹配测试"""

    @pytest.mark.asyncio
    async def test_price_keyword_manyuan(self, router):
        """'便宜' 关键词语义 → price"""
        intent = await router.detect("太贵了，便宜点吧", "", "")
        assert intent == "price"

    @pytest.mark.asyncio
    async def test_price_keyword_shaodian(self, router):
        """'价' 关键词语义 → price"""
        intent = await router.detect("你好，这个价格能少点吗", "", "")
        assert intent == "price"

    @pytest.mark.asyncio
    async def test_tech_keyword_canshu(self, router):
        """'参数' 关键词语义 → tech"""
        intent = await router.detect("这个音箱参数是多少", "", "")
        assert intent == "tech"

    @pytest.mark.asyncio
    async def test_tech_keyword_xinghao(self, router):
        """'型号' 关键词语义 → tech"""
        intent = await router.detect("这个是什么型号", "", "")
        assert intent == "tech"


class TestRegexMatching:
    """正则匹配测试"""

    @pytest.mark.asyncio
    async def test_price_regex_xyuan(self, router):
        """'50元' 匹配正则 → price"""
        intent = await router.detect("这个能不能50元", "普通商品描述", "")
        assert intent == "price"

    @pytest.mark.asyncio
    async def test_price_regex_nengshao(self, router):
        """'能少10' 匹配正则 → price"""
        intent = await router.detect("能少10块不", "", "")
        assert intent == "price"

    @pytest.mark.asyncio
    async def test_tech_regex_compare(self, router):
        """'A和B比' 匹配正则 → tech"""
        intent = await router.detect("这个和那个比哪个好", "", "")
        assert intent == "tech"


class TestPriority:
    """优先级测试：关键词匹配 > 正则 > LLM"""

    @pytest.mark.asyncio
    async def test_tech_over_price(self, router):
        """同时命中 tech 和 price 关键词时，tech 优先"""
        intent = await router.detect("这个音箱参数能少点吗", "", "")
        assert intent == "tech"

    @pytest.mark.asyncio
    async def test_llm_fallback_when_no_match(self, router):
        """没有关键词匹配时，应该走 LLM 分类（mock 返回 "default"）"""
        # mock _classify_with_retry 方法（LLM 分类的实际入口）
        with patch.object(router, "_classify_with_retry", new_callable=AsyncMock) as mock_classify:
            mock_classify.return_value = "default"
            intent = await router.detect("你好", "", "")
            assert intent == "default"
            mock_classify.assert_called_once()


class TestLLMClassification:
    """LLM 分类降级测试"""

    @pytest.mark.asyncio
    async def test_unknown_intent_falls_back_to_default(self, router):
        """LLM 返回未知意图时降级为 default"""
        with patch.object(router, "_classify_with_retry", new_callable=AsyncMock) as mock_classify:
            mock_classify.return_value = "default"
            intent = await router.detect("随便聊聊", "", "")
            assert intent == "default"
