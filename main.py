import asyncio
import base64
import json
import time
import os
import random
import sys

import websockets
from loguru import logger
from dotenv import load_dotenv

from core.config import settings
from core.database import init_db
import core.models  
from core.context_manager import AsyncContextManager
from agents.xianyu_agent import XianyuAgent
from rag.vector_store import VectorStore
from rag.knowledge_loader import KnowledgeLoader
from XianyuApis import XianyuApis
from utils.xianyu_utils import (
    generate_mid, generate_uuid, trans_cookies, generate_device_id, decrypt
)


# ========== 配置日志 ==========
logger.remove()
logger.add(
    sys.stderr,
    level=settings.LOG_LEVEL,
    format="<green>{time:HH:mm:ss}</green> | <level>{level: <8}</level> | <level>{message}</level>"
)


class XianyuLive:
    """闲鱼 WebSocket 实时通信主类"""

    BASE_URL = "wss://wss-goofish.dingtalk.com/"

    def __init__(
        self,
        cookies_str: str,
        agent: XianyuAgent,
        context_manager: AsyncContextManager,
    ):
        # --- 闲鱼 API ---
        self.xianyu = XianyuApis()
        self.cookies_str = cookies_str
        self.cookies = trans_cookies(cookies_str)
        self.xianyu.session.cookies.update(self.cookies)
        self.myid = self.cookies["unb"]
        self.device_id = generate_device_id(self.myid)

        # --- Agent ---
        self.agent = agent
        self.context_manager = context_manager

        # --- 连接状态 ---
        self.current_token = None
        self.last_token_refresh_time = 0
        self.connection_restart_flag = False

        # --- 心跳 ---
        self.last_heartbeat_time = 0
        self.last_heartbeat_response = 0

        # --- 人工接管 ---
        self.manual_mode_conversations: set = set()
        self.manual_mode_timestamps: dict = {}

        # --- 任务引用 ---
        self.heartbeat_task = None
        self.token_refresh_task = None
        self.ws = None

    # ========== Token 管理 ==========

    async def refresh_token(self):
        """刷新 WebSocket 连接 Token"""
        try:
            logger.info("刷新 Token...")
            result = self.xianyu.get_token(self.device_id)
            if "data" in result and "accessToken" in result["data"]:
                self.current_token = result["data"]["accessToken"]
                self.last_token_refresh_time = time.time()
                logger.info("Token 刷新成功")
                return self.current_token
        except Exception as e:
            logger.error(f"Token 刷新失败: {e}")
        return None

    async def token_refresh_loop(self):
        """后台任务：定时刷新 Token"""
        while True:
            try:
                if time.time() - self.last_token_refresh_time >= settings.TOKEN_REFRESH_INTERVAL:
                    logger.info("Token 即将过期，准备刷新...")
                    new_token = await self.refresh_token()
                    if new_token:
                        self.connection_restart_flag = True
                        if self.ws:
                            await self.ws.close()
                        break
                await asyncio.sleep(60)
            except Exception as e:
                logger.error(f"Token 刷新循环出错: {e}")
                await asyncio.sleep(60)

    # ========== 消息发送 ==========

    async def send_msg(self, ws, chat_id: str, to_id: str, text: str):
        """发送文本消息"""
        text_payload = {
            "contentType": 1,
            "text": {"text": text}
        }
        text_base64 = base64.b64encode(json.dumps(text_payload).encode()).decode()

        msg = {
            "lwp": "/r/MessageSend/sendByReceiverScope",
            "headers": {"mid": generate_mid()},
            "body": [
                {
                    "uuid": generate_uuid(),
                    "cid": f"{chat_id}@goofish",
                    "conversationType": 1,
                    "content": {
                        "contentType": 101,
                        "custom": {"type": 1, "data": text_base64}
                    },
                    "redPointPolicy": 0,
                    "extension": {"extJson": "{}"},
                    "ctx": {"appVersion": "1.0", "platform": "web"},
                    "mtags": {},
                    "msgReadStatusSetting": 1,
                },
                {
                    "actualReceivers": [
                        f"{to_id}@goofish",
                        f"{self.myid}@goofish",
                    ]
                }
            ]
        }
        await ws.send(json.dumps(msg))

    # ========== 连接初始化 ==========

    async def init_connection(self, ws):
        """初始化 WebSocket 连接注册"""
        if not self.current_token or (time.time() - self.last_token_refresh_time) >= settings.TOKEN_REFRESH_INTERVAL:
            await self.refresh_token()

        if not self.current_token:
            raise Exception("Token 获取失败")

        # 注册连接
        reg_msg = {
            "lwp": "/reg",
            "headers": {
                "cache-header": "app-key token ua wv",
                "app-key": "444e9908a51d1cb236a27862abc769c9",
                "token": self.current_token,
                "ua": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/133.0.0.0 Safari/537.36 DingTalk(2.1.5)",
                "dt": "j",
                "wv": "im:3,au:3,sy:6",
                "sync": "0,0;0;0;",
                "did": self.device_id,
                "mid": generate_mid(),
            }
        }
        await ws.send(json.dumps(reg_msg))
        await asyncio.sleep(1)

        # 同步状态
        sync_msg = {
            "lwp": "/r/SyncStatus/ackDiff",
            "headers": {"mid": "5701741704675979 0"},
            "body": [{
                "pipeline": "sync", "tooLong2Tag": "PNM,1", "channel": "sync",
                "topic": "sync", "highPts": 0,
                "pts": int(time.time() * 1000) * 1000, "seq": 0,
                "timestamp": int(time.time() * 1000),
            }]
        }
        await ws.send(json.dumps(sync_msg))
        logger.info("连接注册完成")

    # ========== 消息类型判断 ==========

    def is_chat_message(self, message: dict) -> bool:
        try:
            return (
                isinstance(message, dict)
                and "1" in message
                and isinstance(message["1"], dict)
                and "10" in message["1"]
                and isinstance(message["1"]["10"], dict)
                and "reminderContent" in message["1"]["10"]
            )
        except Exception:
            return False

    def is_sync_package(self, message_data: dict) -> bool:
        try:
            return (
                isinstance(message_data, dict)
                and "body" in message_data
                and "syncPushPackage" in message_data["body"]
                and "data" in message_data["body"]["syncPushPackage"]
                and len(message_data["body"]["syncPushPackage"]["data"]) > 0
            )
        except Exception:
            return False

    def is_bracket_system_message(self, text: str) -> bool:
        text = text.strip()
        return text.startswith("[") and text.endswith("]")

    def check_toggle_keyword(self, text: str) -> bool:
        return text.strip() == settings.TOGGLE_KEYWORDS

    # ========== 人工接管 ==========

    def is_manual_mode(self, chat_id: str) -> bool:
        if chat_id not in self.manual_mode_conversations:
            return False
        if chat_id in self.manual_mode_timestamps:
            if time.time() - self.manual_mode_timestamps[chat_id] > 3600:
                self.manual_mode_conversations.discard(chat_id)
                del self.manual_mode_timestamps[chat_id]
                return False
        return True

    def toggle_manual_mode(self, chat_id: str) -> str:
        if chat_id in self.manual_mode_conversations:
            self.manual_mode_conversations.discard(chat_id)
            self.manual_mode_timestamps.pop(chat_id, None)
            return "auto"
        else:
            self.manual_mode_conversations.add(chat_id)
            self.manual_mode_timestamps[chat_id] = time.time()
            return "manual"

    # ========== 消息处理 ==========

    def build_item_description(self, item_info: dict) -> str:
        """构建商品描述文本"""
        title = item_info.get("title", "")
        desc = item_info.get("desc", "")
        price = round(float(item_info.get("soldPrice", 0)) / 100, 2)
        return json.dumps({
            "title": title,
            "desc": desc,
            "price": f"¥{price}",
        }, ensure_ascii=False)

    async def handle_message(self, message_data: dict, websocket):
        """处理所有类型的消息"""
        try:
            # 1. 通用 ACK
            try:
                ack = {
                    "code": 200,
                    "headers": {
                        "mid": message_data.get("headers", {}).get("mid", generate_mid()),
                        "sid": message_data.get("headers", {}).get("sid", ""),
                    }
                }
                for key in ["app-key", "ua", "dt"]:
                    if key in message_data.get("headers", {}):
                        ack["headers"][key] = message_data["headers"][key]
                await websocket.send(json.dumps(ack))
            except Exception:
                pass

            # 2. 检查是否为同步包
            if not self.is_sync_package(message_data):
                return

            # 3. 解密数据
            sync_data = message_data["body"]["syncPushPackage"]["data"][0]
            if "data" not in sync_data:
                return

            try:
                data = sync_data["data"]
                try:
                    data = base64.b64decode(data).decode("utf-8")
                    json.loads(data)
                    return  # 无需解密的 JSON
                except Exception:
                    decrypted = decrypt(data)
                    message = json.loads(decrypted)
            except Exception as e:
                logger.error(f"消息解密失败: {e}")
                return

            # 4. 订单消息跳过
            try:
                reminder = message.get("3", {}).get("redReminder", "")
                if reminder in ("等待买家付款", "交易关闭", "等待卖家发货"):
                    logger.info(f"订单消息: {reminder}")
                    return
            except Exception:
                pass

            # 5. 非聊天消息跳过
            if not self.is_chat_message(message):
                return

            # 6. 提取消息信息
            create_time = int(message["1"]["5"])
            send_user_id = message["1"]["10"]["senderUserId"]
            send_message = message["1"]["10"]["reminderContent"]

            # 过期消息丢弃
            if (time.time() * 1000 - create_time) > settings.MESSAGE_EXPIRE_TIME:
                return

            # 获取商品 ID 和会话 ID
            url_info = message["1"]["10"].get("reminderUrl", "")
            item_id = url_info.split("itemId=")[1].split("&")[0] if "itemId=" in url_info else None
            chat_id = message["1"]["2"].split("@")[0]

            if not item_id:
                return

            # 7. 卖家自己的消息（控制命令）
            if send_user_id == self.myid:
                if self.check_toggle_keyword(send_message):
                    mode = self.toggle_manual_mode(chat_id)
                    logger.info(f"{'🔴 人工接管' if mode == 'manual' else '🟢 恢复自动'} (会话: {chat_id})")
                return

            logger.info(f"买家消息 | 商品:{item_id} | 会话:{chat_id} | {send_message[:30]}")

            # 8. 人工模式跳过
            if self.is_manual_mode(chat_id):
                await self.context_manager.add_message(chat_id, send_user_id, item_id, "user", send_message)
                return

            # 9. 系统消息跳过
            if self.is_bracket_system_message(send_message):
                return

            # 10. 获取商品信息
            item_info = await self.context_manager.get_item_info(item_id)
            if not item_info:
                api_result = self.xianyu.get_item_info(item_id)
                if "data" in api_result and "itemDO" in api_result["data"]:
                    item_info = api_result["data"]["itemDO"]
                    await self.context_manager.save_item_info(item_id, item_info)
                else:
                    logger.warning("获取商品信息失败")
                    return

            item_desc = f"商品信息：{self.build_item_description(item_info)}"

            # 11. 获取上下文 + 生成回复
            context = await self.context_manager.get_context(chat_id)
            bargain_count = await self.context_manager.get_bargain_count(chat_id)

            reply = await self.agent.generate_reply(
                user_msg=send_message,
                item_desc=item_desc,
                context=context,
                bargain_count=bargain_count,
                item_id=item_id,
            )

            if reply == "-":
                logger.info("无需回复")
                return

            # 12. 保存消息到历史
            await self.context_manager.add_message(chat_id, send_user_id, item_id, "user", send_message)

            # 议价意图增加计数
            if hasattr(self.agent, "last_intent") and self.agent.last_intent == "price":
                await self.context_manager.increment_bargain_count(chat_id)

            await self.context_manager.add_message(chat_id, self.myid, item_id, "assistant", reply)
            logger.info(f"回复: {reply[:50]}")

            # 13. 模拟人工输入延迟
            if settings.SIMULATE_HUMAN_TYPING:
                delay = random.uniform(0, 1) + len(reply) * random.uniform(0.1, 0.3)
                delay = min(delay, 10.0)
                await asyncio.sleep(delay)

            # 14. 发送回复
            await self.send_msg(websocket, chat_id, send_user_id, reply)

        except Exception as e:
            logger.error(f"处理消息出错: {e}")

    # ========== 心跳 ==========

    async def heartbeat_loop(self, ws):
        """心跳维护循环"""
        while True:
            try:
                if time.time() - self.last_heartbeat_time >= settings.HEARTBEAT_INTERVAL:
                    heartbeat_msg = {
                        "lwp": "/!",
                        "headers": {"mid": generate_mid()}
                    }
                    await ws.send(json.dumps(heartbeat_msg))
                    self.last_heartbeat_time = time.time()

                if (time.time() - self.last_heartbeat_response) > (settings.HEARTBEAT_INTERVAL + settings.HEARTBEAT_TIMEOUT):
                    logger.warning("心跳超时，重连...")
                    break

                await asyncio.sleep(1)
            except Exception as e:
                logger.error(f"心跳循环出错: {e}")
                break

    # ========== 主循环 ==========

    async def run(self):
        """主运行循环（带自动重连）"""
        while True:
            try:
                self.connection_restart_flag = False

                headers = {
                    "Cookie": self.cookies_str,
                    "Host": "wss-goofish.dingtalk.com",
                    "Connection": "Upgrade",
                    "Origin": "https://www.goofish.com",
                    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/133.0.0.0",
                }

                async with websockets.connect(self.BASE_URL, extra_headers=headers) as websocket:
                    self.ws = websocket
                    await self.init_connection(websocket)

                    self.last_heartbeat_time = time.time()
                    self.last_heartbeat_response = time.time()

                    self.heartbeat_task = asyncio.create_task(self.heartbeat_loop(websocket))
                    self.token_refresh_task = asyncio.create_task(self.token_refresh_loop())

                    async for message in websocket:
                        if self.connection_restart_flag:
                            break

                        try:
                            message_data = json.loads(message)

                            # 心跳响应
                            if (
                                isinstance(message_data, dict)
                                and "headers" in message_data
                                and message_data.get("code") == 200
                            ):
                                self.last_heartbeat_response = time.time()
                                continue

                            await self.handle_message(message_data, websocket)

                        except json.JSONDecodeError:
                            pass
                        except Exception as e:
                            logger.error(f"消息处理错误: {e}")

            except websockets.exceptions.ConnectionClosed:
                logger.warning("WebSocket 连接关闭")
            except Exception as e:
                logger.error(f"连接错误: {e}")
            finally:
                # 清理任务
                for task in [self.heartbeat_task, self.token_refresh_task]:
                    if task:
                        task.cancel()
                        try:
                            await task
                        except asyncio.CancelledError:
                            pass

                if self.connection_restart_flag:
                    logger.info("主动重启，立即重连...")
                else:
                    logger.info("5秒后重连...")
                    await asyncio.sleep(5)


# ========== 启动 ==========

async def main():
    """应用启动入口"""

    # 1. 初始化数据库
    logger.info("初始化数据库...")
    await init_db()

    # 2. 初始化向量库（pgvector，与业务共用 PostgreSQL）
    vector_store = None
    if settings.RAG_ENABLED:
        logger.info("初始化 RAG 向量库（pgvector）...")
        vector_store = VectorStore()
        loader = KnowledgeLoader(vector_store)
        if os.path.exists(settings.RAG_KB_DIR):
            await loader.load_from_directory(settings.RAG_KB_DIR)
            stats = await vector_store.get_stats()
            logger.info(f"知识库加载完成: {stats['total_docs']} 条文档")

    # 3. 初始化 Agent
    logger.info("初始化 AI Agent...")
    agent = XianyuAgent(vector_store=vector_store)

    # 4. 初始化上下文管理器
    context_manager = AsyncContextManager()

    # 5. 启动 WebSocket 服务
    logger.info("启动闲鱼 WebSocket 服务...")
    live = XianyuLive(
        cookies_str=settings.COOKIES_STR,
        agent=agent,
        context_manager=context_manager,
    )
    await live.run()


if __name__ == "__main__":
    # 加载环境变量
    if os.path.exists(".env"):
        load_dotenv()

    logger.info(f"模型: {settings.MODEL_NAME} | RAG: {settings.RAG_ENABLED}")
    asyncio.run(main())
