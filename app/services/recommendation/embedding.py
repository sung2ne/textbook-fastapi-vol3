import logging
from datetime import datetime

import numpy as np
from openai import AsyncOpenAI
from sqlmodel import Session, select

from app.config import settings
from app.models import Product
from app.models.recommendation import ProductEmbedding

logger = logging.getLogger(__name__)

EMBED_BATCH = 100  # 한 번의 요청에 담는 상품 수
MAX_TEXT_CHARS = 1000  # 상품 한 건에서 임베딩에 쓰는 글자 수


class EmbeddingRecommender:
    """임베딩 기반 추천"""

    def __init__(self):
        self._client: AsyncOpenAI | None = None
        self.vectors: dict[int, np.ndarray] = {}
        self.ids: list[int] = []
        self.index: dict[int, int] = {}
        self.matrix: np.ndarray | None = None  # 길이를 1로 맞춘 벡터, 행마다 상품 하나

    @property
    def available(self) -> bool:
        """키가 없으면 임베딩 추천만 건너뜁니다."""
        return bool(settings.OPENAI_API_KEY)

    @property
    def client(self) -> AsyncOpenAI:
        # 모듈을 불러올 때가 아니라 처음 쓸 때 만듭니다 (키가 없어도 앱이 뜨도록)
        if self._client is None:
            self._client = AsyncOpenAI(api_key=settings.OPENAI_API_KEY)
        return self._client

    def _product_text(self, product: Product) -> str:
        return f"{product.name}. {product.description or ''}"[:MAX_TEXT_CHARS]

    async def get_embeddings(self, texts: list[str]) -> list[np.ndarray]:
        """텍스트 여러 개를 한 번의 요청으로 임베딩"""
        response = await self.client.embeddings.create(
            model=settings.AI_MODEL_EMBEDDING,
            input=texts
        )
        data = sorted(response.data, key=lambda d: d.index)
        return [np.asarray(d.embedding, dtype=np.float32) for d in data]

    async def _embed_and_save(
        self,
        session: Session,
        products: list[Product],
        saved: dict[int, ProductEmbedding]
    ) -> dict[int, np.ndarray]:
        """상품들을 묶음으로 임베딩하고 DB에 저장"""
        created: dict[int, np.ndarray] = {}

        for i in range(0, len(products), EMBED_BATCH):
            chunk = products[i:i + EMBED_BATCH]
            embeddings = await self.get_embeddings(
                [self._product_text(p) for p in chunk]
            )

            for product, embedding in zip(chunk, embeddings):
                created[product.id] = embedding
                pe = saved.get(product.id)
                if pe:
                    pe.embedding = embedding.tobytes()
                    pe.updated_at = datetime.now()
                    session.add(pe)
                else:
                    session.add(ProductEmbedding(
                        product_id=product.id,
                        embedding=embedding.tobytes()
                    ))

            # 묶음마다 저장해 두면 중간에 실패해도 앞 묶음은 남습니다
            session.commit()

        return created

    async def build_product_embeddings(self, session: Session):
        """상품 임베딩 구축: 없거나 상품이 바뀐 것만 새로 만듭니다."""
        products = session.exec(
            select(Product).where(Product.is_active == True).order_by(Product.id)
        ).all()
        saved = {pe.product_id: pe for pe in session.exec(select(ProductEmbedding)).all()}

        vectors: dict[int, np.ndarray] = {}
        to_embed: list[Product] = []

        for product in products:
            pe = saved.get(product.id)
            stale = pe and product.updated_at and product.updated_at > pe.updated_at
            if pe and not stale:
                vectors[product.id] = np.frombuffer(pe.embedding, dtype=np.float32)
            else:
                to_embed.append(product)

        vectors.update(await self._embed_and_save(session, to_embed, saved))
        self._set_vectors(vectors)

    async def add_product(self, session: Session, product: Product):
        """새 상품 하나의 임베딩을 만들어 메모리와 DB에 더합니다."""
        saved = {
            pe.product_id: pe
            for pe in session.exec(
                select(ProductEmbedding).where(ProductEmbedding.product_id == product.id)
            ).all()
        }
        created = await self._embed_and_save(session, [product], saved)
        self._set_vectors({**self.vectors, **created})

    def _set_vectors(self, vectors: dict[int, np.ndarray]):
        """벡터를 길이 1로 맞춰 한 행렬로 쌓습니다. 이러면 내적이 곧 코사인 유사도입니다."""
        self.vectors = vectors
        if not vectors:
            self.ids, self.index, self.matrix = [], {}, None
            return

        ids = sorted(vectors)
        matrix = np.stack([vectors[pid] for pid in ids])
        norms = np.linalg.norm(matrix, axis=1, keepdims=True)
        matrix = matrix / np.clip(norms, 1e-12, None)

        self.ids = ids
        self.index = {pid: i for i, pid in enumerate(ids)}
        self.matrix = matrix

    def find_similar(
        self,
        product_id: int,
        top_k: int = 10
    ) -> list[tuple[int, float]]:
        """유사 상품 찾기"""
        idx = self.index.get(product_id)
        if idx is None or self.matrix is None:
            return []

        # 길이 1로 맞춘 벡터끼리의 내적 = 코사인 유사도
        similarities = self.matrix @ self.matrix[idx]
        similarities[idx] = -1

        top_indices = np.argsort(-similarities, kind="stable")[:top_k]

        return [
            (self.ids[int(i)], float(similarities[i]))
            for i in top_indices
            if similarities[i] > 0
        ]
