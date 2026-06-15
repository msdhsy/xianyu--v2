"""
知识库加载器

学习点：
  - 从本地文件系统加载知识文档
  - 将文本转为向量存入 PostgreSQL
  - 支持多种文档格式（txt, json）
  - 去重：加载前清空旧数据，避免重复插入
"""
import json
import os
from loguru import logger

from rag.vector_store import VectorStore


class KnowledgeLoader:
    """知识库加载器"""

    def __init__(self, vector_store: VectorStore):
        self.vector_store = vector_store

    async def load_from_directory(self, kb_dir: str) -> list[dict]:
        """
        从目录加载所有知识文档

        目录结构：
          kb_dir/
            item_example/          # 商品专属知识
              faq.txt              # 常见问题
              specs.json           # 规格参数
            general/               # 全局规则
              platform_rules.txt   # 平台规则

        返回加载的文档列表
        """
        if not os.path.exists(kb_dir):
            logger.warning(f"知识库目录不存在: {kb_dir}")
            return []

        all_documents = []

        # 遍历知识库目录
        for item_dir in os.listdir(kb_dir):
            item_path = os.path.join(kb_dir, item_dir)
            if not os.path.isdir(item_path):
                continue

            item_id = item_dir  # 目录名即为商品 ID

            # 加载目录下所有文档
            for filename in os.listdir(item_path):
                filepath = os.path.join(item_path, filename)
                if not os.path.isfile(filepath):
                    continue

                # 确定文档类型
                doc_type = self._infer_doc_type(filename)

                # 读取内容
                content = self._read_file(filepath)
                if not content:
                    continue

                all_documents.append({
                    "content": content,
                    "item_id": item_id,
                    "doc_type": doc_type,
                })

                logger.debug(f"已加载: {filepath} (type={doc_type})")

        if not all_documents:
            logger.warning(f"知识库目录为空: {kb_dir}")
            return []

        logger.info(f"从 {kb_dir} 加载了 {len(all_documents)} 条文档")

        # 批量写入向量库（内部会清空旧数据防止重复）
        await self.vector_store.add_documents_batch(all_documents)

        return all_documents

    def _read_file(self, filepath: str) -> str:
        """读取文件内容"""
        try:
            with open(filepath, "r", encoding="utf-8") as f:
                return f.read().strip()
        except Exception as e:
            logger.error(f"读取文件失败: {filepath}, {e}")
            return ""

    def _infer_doc_type(self, filename: str) -> str:
        """根据文件名推断文档类型"""
        name_lower = filename.lower()
        if "faq" in name_lower:
            return "faq"
        elif "spec" in name_lower:
            return "spec"
        elif "policy" in name_lower or "rules" in name_lower or "rule" in name_lower:
            return "policy"
        return "general"
