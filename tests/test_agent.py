"""
XianyuAgent 测试

测试 Agent 的安全过滤和回复生成逻辑。
"""
import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest
from unittest.mock import MagicMock, AsyncMock, patch

from agents.xianyu_agent import XianyuAgent


@pytest.fixture
def agent():
    """创建 XianyuAgent（mock LLM + mock vector_store）"""
    return XianyuAgent(vector_store=None)


class TestSafeFilter:
    """安全过滤测试"""

    def test_block_wechat(self, agent):
        """包含'微信'应被拦截"""
        result = agent._safe_filter("加我微信详聊")
        assert "安全提醒" in result

    def test_block_qq(self, agent):
        """包含'QQ'应被拦截"""
        result = agent._safe_filter("加QQ群吧")
        assert "安全提醒" in result

    def test_block_alipay(self, agent):
        """包含'支付宝'应被拦截"""
        result = agent._safe_filter("可以支付宝转账吗")
        assert "安全提醒" in result

    def test_allow_normal_reply(self, agent):
        """正常回复不被拦截"""
        result = agent._safe_filter("好的，今天可以发货")
        assert result == "好的，今天可以发货"


class TestFormatHistory:
    """历史格式化测试"""

    def test_format_normal(self, agent):
        """正常历史格式化"""
        context = [
            {"role": "user", "content": "在吗"},
            {"role": "assistant", "content": "在的"},
            {"role": "user", "content": "这个多少钱"},
        ]
        result = agent._format_history(context)
        expected = "user: 在吗\nassistant: 在的\nuser: 这个多少钱"
        assert result == expected

    def test_format_skips_system(self, agent):
        """跳过 system 角色消息"""
        context = [
            {"role": "user", "content": "在吗"},
            {"role": "system", "content": "议价次数: 1"},
            {"role": "assistant", "content": "在的"},
        ]
        result = agent._format_history(context)
        assert "system" not in result
        assert "议价次数" not in result
        assert "user: 在吗" in result
        assert "assistant: 在的" in result
