"""
pytest 配置文件：测试中 mock 环境变量，避免触发 pydantic 校验报错
"""
import os
import sys

# 在导入任何项目模块之前，设置测试用的环境变量
# pydantic-settings 加载 .env 后会被 os.environ 覆盖
os.environ["API_KEY"] = "sk-test-fake-key-for-testing"
os.environ["COOKIES_STR"] = "test_cookies_for_testing"

# 确保 tests 目录可以导入项目模块
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
