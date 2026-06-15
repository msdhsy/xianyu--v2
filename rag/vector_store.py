"""
向量存储（pgvector 版本）

学习点：
  - pgvector 是 PostgreSQL 的向量扩展，不需要额外数据库
  - Embedding 由 OpenAI API 生成
  - 相似度搜索用 SQL（不用专用 API）
  - 批量添加文档时自动清空旧数据（去重）
  - 每批插入 100 条，避免单次事务过大
"""
from typing import Optional

from langchain_openai import OpenAIEmbeddings
from loguru import logger
from sqlalchemy import select, delete, text, func
from sqlalchemy.ext.asyncio import AsyncSession

from core.config import settings
from core.database import async_session
from core.models import KnowledgeDoc


class VectorStore:
    """
    pgvector 向量存储（PostgreSQL 原生）

    工作流程：
      1. 文本 → OpenAI Embedding API → 1536 维向量
      2. 向量 + 原文 + 元数据 → knowledge_docs 表
      3. 查询时：用户问题 → 向量 → SQL 相似度搜索
    """

    BATCH_SIZE = 100  # 单次 INSERT 批次大小

    def __init__(self):
        self.embeddings = OpenAIEmbeddings(
            model="text-embedding-v3",
            api_key=settings.API_KEY,
            base_url=settings.MODEL_BASE_URL,
        )
        logger.info("VectorStore 初始化完成（pgvector 版本）")

    def _get_embedding(self, text: str) -> list[float]:
        """将文本转换为向量（单条）"""
        return self.embeddings.embed_query(text)

    def _get_embeddings_batch(self, texts: list[str]) -> list[list[float]]:
        """批量生成向量（比逐条调用效率高）"""
        return self.embeddings.embed_documents(texts)

    async def add_document(
        self,
        content: str,
        item_id: str,
        doc_type: str = "general",
    ):
        """添加单条文档到向量库"""
        embedding = self._get_embedding(content)

        async with async_session() as db:
            try:
                doc = KnowledgeDoc(
                    item_id=item_id,
                    doc_type=doc_type,
                    content=content,
                    embedding=embedding,
                )
                db.add(doc)
                await db.commit()
                logger.debug(f"文档已添加: item_id={item_id}, type={doc_type}")
            except Exception as e:
                await db.rollback()
                logger.error(f"添加文档失败: {e}")

    async def add_documents_batch(self, documents: list[dict]):
        """
        批量添加文档（去重：加载前清空所有旧数据，避免重复）

        documents 格式：
        [{"content": "...", "item_id": "...", "doc_type": "..."}]
        """
        if not documents:
            return

        # 1. 清空旧数据（避免重复加载）
        async with async_session() as db:
            try:
                await db.execute(delete(KnowledgeDoc))
                await db.commit()
                logger.info("已清空知识库旧数据")
            except Exception as e:
                await db.rollback()
                logger.error(f"清空知识库失败: {e}")
                return

        # 2. 分批生成 Embedding 和写入（避免一次 API 调用太多文本）
        total = len(documents)
        for i in range(0, total, self.BATCH_SIZE):
            batch = documents[i:i + self.BATCH_SIZE]
            texts = [doc["content"] for doc in batch]
            embeddings = self._get_embeddings_batch(texts)

            async with async_session() as db:
                try:
                    for doc, emb in zip(batch, embeddings):
                        kb_doc = KnowledgeDoc(
                            item_id=doc.get("item_id", ""),
                            doc_type=doc.get("doc_type", "general"),
                            content=doc["content"],
                            embedding=emb,
                        )
                        db.add(kb_doc)
                    await db.commit()
                    logger.info(f"已写入 {min(i + self.BATCH_SIZE, total)}/{total} 条文档")
                except Exception as e:
                    await db.rollback()
                    logger.error(f"批量写入文档失败 (batch {i}): {e}")

        logger.info(f"批量添加 {total} 条文档完成")

    async def search(
        self,
        query: str,
        item_id: Optional[str] = None,
        n_results: int = 3,
    ) -> list[str]:
        """
        相似度搜索（核心方法）

        流程：
          1. 用户问题 → Embedding → 查询向量
          2. SQL: SELECT content FROM knowledge_docs
                  ORDER BY embedding <=> query_vector  -- 余弦距离
                  LIMIT n_results
          3. 返回最相似的文档内容

        学习点：
          - `<=>` 是 pgvector 的余弦距离操作符（越小越相似）
          - 也可以用 `<->` (L2 欧氏距离) 或 `<#>` (内积)
        """
        query_embedding = self._get_embedding(query)
        embedding_str = "[" + ",".join(str(x) for x in query_embedding) + "]"

        async with async_session() as db:
            try:
                if item_id:
                    sql = text("""
                        SELECT content
                        FROM knowledge_docs
                        WHERE item_id = :item_id
                        ORDER BY embedding <=> :query_vector
                        LIMIT :n_results
                    """)
                    params = {
                        "item_id": item_id,
                        "query_vector": embedding_str,
                        "n_results": n_results,
                    }
                else:
                    sql = text("""
                        SELECT content
                        FROM knowledge_docs
                        ORDER BY embedding <=> :query_vector
                        LIMIT :n_results
                    """)
                    params = {
                        "query_vector": embedding_str,
                        "n_results": n_results,
                    }

                result = await db.execute(sql, params)
                rows = result.fetchall()
                contents = [row[0] for row in rows]

                logger.debug(f"向量搜索完成: 找到 {len(contents)} 条结果")
                return contents

            except Exception as e:
                logger.error(f"向量搜索失败: {e}")
                return []

    async def delete_by_item(self, item_id: str):
        """删除指定商品的所有文档"""
        async with async_session() as db:
            try:
                await db.execute(
                    delete(KnowledgeDoc).where(KnowledgeDoc.item_id == item_id)
                )
                await db.commit()
                logger.info(f"已删除 item_id={item_id} 的所有文档")
            except Exception as e:
                await db.rollback()
                logger.error(f"删除文档失败: {e}")

    async def get_stats(self) -> dict:
        """获取向量库统计信息"""
        async with async_session() as db:
            result = await db.execute(select(func.count(KnowledgeDoc.id)))
            total = result.scalar()
            return {
                "total_docs": total or 0,
                "backend": "pgvector (PostgreSQL)",
            }
