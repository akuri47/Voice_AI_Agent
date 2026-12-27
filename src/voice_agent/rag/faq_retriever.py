from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from langchain_core.documents import Document
from langchain_core.embeddings import Embeddings
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.prompts import ChatPromptTemplate
from langchain_core.vectorstores import InMemoryVectorStore
from pydantic import BaseModel

from voice_agent.schemas import RAGResult

_STOPWORDS = frozenset(
    {
        "the", "is", "are", "what", "will", "how", "much", "for", "and", "or",
        "to", "of", "in", "my", "do", "you", "does", "a", "an", "it", "be",
        "can", "i", "me", "please", "tell", "about", "cost", "price", "charge", "fee",
    }
)


class _RAGGroundedAnswer(BaseModel):
    found: bool
    answer: str
    matched_sources: list[str]


class FAQKnowledgeBase:
    """Grounded RAG retriever over the repair service's FAQ and price list."""

    UNKNOWN_HANDOFF_MSG = (
        "I don't know the exact answer or repair cost from our FAQ and fixed price list. "
        "I am passing your request to a human specialist so they can give you an accurate quote."
    )

    def __init__(
        self,
        faq_path: Path = Path("data/faq_and_pricing.md"),
        embeddings: Embeddings | None = None,
        llm: BaseChatModel | None = None,
    ) -> None:
        self.faq_path = faq_path
        self.embeddings = embeddings
        self.llm = llm
        self.documents = self._load_chunks(faq_path)
        self._vector_store: InMemoryVectorStore | None = None
        if embeddings is not None and self.documents:
            self._vector_store = InMemoryVectorStore.from_documents(self.documents, embeddings)

    @staticmethod
    def _load_chunks(faq_path: Path) -> list[Document]:
        text = faq_path.read_text(encoding="utf-8")
        sections = re.split(r"(?m)^##\s+", text)
        docs: list[Document] = []
        for raw in sections:
            cleaned = raw.strip()
            if not cleaned or cleaned.startswith("# "):
                continue
            lines = cleaned.splitlines()
            heading = lines[0].strip()
            body = "\n".join(lines[1:]).strip()
            if body:
                docs.append(
                    Document(
                        page_content=f"{heading}\n{body}",
                        metadata={"section": heading, "source": str(faq_path)},
                    )
                )
        return docs

    @staticmethod
    def _tokenize(text: str) -> set[str]:
        return {tok for tok in re.findall(r"[a-z0-9]+", text.lower()) if tok not in _STOPWORDS}

    def retrieve(self, query: str, k: int = 3) -> list[tuple[Document, float]]:
        """Retrieve top-k FAQ sections using embeddings when configured, else token overlap."""
        if self._vector_store is not None:
            return self._vector_store.similarity_search_with_score(query, k=k)

        q_tokens = self._tokenize(query)
        scored: list[tuple[Document, float]] = []
        for doc in self.documents:
            d_tokens = self._tokenize(doc.page_content)
            if not q_tokens or not d_tokens:
                score = 0.0
            else:
                overlap = len(q_tokens & d_tokens)
                score = overlap / max(1, len(q_tokens))
            scored.append((doc, score))
        scored.sort(key=lambda pair: pair[1], reverse=True)
        return scored[:k]

    @staticmethod
    def _is_unlisted_general_cost_query(question: str) -> bool:
        q = question.lower()
        asks_cost = any(
            w in q
            for w in ("cost", "price", "charge", "kitna", "kharcha", "rate", "fee", "estimate", "bill", "quote", "amount")
        )
        if not asks_cost:
            return False
        if "cancel" in q or "cancellation" in q:
            return False
        unlisted_part_terms = (
            "motor", "pcb", "compressor", "panel", "coil", "drum", "board", "total", "repairing", "fixing"
        )
        if any(term in q for term in unlisted_part_terms):
            return True
        if "replacement" in q and "fuse replacement" not in q:
            return True
        known_fixed_phrases = (
            "visiting",
            "inspection",
            "general servicing",
            "ac servicing",
            "filter clean",
            "drain pump",
            "fuse replacement",
            "gas top-up",
            "gas refill",
        )
        return not any(phrase in q for phrase in known_fixed_phrases)

    def answer_question(
        self,
        question: str,
        appliance_type: str | None = None,
        strict_error_mode: bool = False,
    ) -> RAGResult:
        """Answer from FAQ/pricing or explicitly report unknown and flag human handoff."""
        enriched_query = f"{appliance_type}: {question}" if appliance_type else question
        hits = self.retrieve(enriched_query, k=3)
        sources = [doc.metadata.get("section", "FAQ") for doc, score in hits if score > 0]

        if self._is_unlisted_general_cost_query(question):
            return RAGResult(
                question=question,
                found=False,
                answer=self.UNKNOWN_HANDOFF_MSG,
                matched_sources=sources,
                requires_human_handoff=True,
            )

        if self.llm is not None and not self._is_mock_llm(self.llm):
            context_block = "\n\n---\n\n".join(
                f"[{doc.metadata.get('section', 'FAQ')}]\n{doc.page_content}" for doc, _ in hits
            )
            prompt = ChatPromptTemplate.from_messages(
                [
                    (
                        "system",
                        "You answer customer repair questions ONLY using the provided FAQ & Price List context. "
                        "Set found=true ONLY when the context states a clear answer or exact fixed price for what was asked. "
                        "If the question asks for a general/un-diagnosed repair quote (e.g., 'How much will the repair cost?') "
                        "or an unlisted appliance/service, set found=false and explain that you do not know and are passing "
                        "the customer to a human agent.",
                    ),
                    ("human", "Context:\n{context}\n\nCustomer question: {question}"),
                ]
            )
            try:
                chain = prompt | self.llm.with_structured_output(_RAGGroundedAnswer)
                res = chain.invoke({"context": context_block, "question": enriched_query})
                if not isinstance(res, _RAGGroundedAnswer):
                    if isinstance(res, dict):
                        res = _RAGGroundedAnswer.model_validate(res)
                    else:
                        raise ValueError("Invalid structured RAG output")
            except Exception:
                if strict_error_mode:
                    raise
                return RAGResult(
                    question=question,
                    found=False,
                    answer=self.UNKNOWN_HANDOFF_MSG,
                    matched_sources=sources,
                    requires_human_handoff=True,
                )
            if not res.found:
                return RAGResult(
                    question=question,
                    found=False,
                    answer=res.answer or self.UNKNOWN_HANDOFF_MSG,
                    matched_sources=res.matched_sources or sources,
                    requires_human_handoff=True,
                )
            return RAGResult(
                question=question,
                found=True,
                answer=res.answer,
                matched_sources=res.matched_sources or sources,
                requires_human_handoff=False,
            )

        # Deterministic offline RAG synthesis from top matching chunk
        if not hits or hits[0][1] <= 0.15:
            return RAGResult(
                question=question,
                found=False,
                answer=self.UNKNOWN_HANDOFF_MSG,
                matched_sources=[],
                requires_human_handoff=True,
            )

        top_doc, _ = hits[0]
        section = top_doc.metadata.get("section", "FAQ")
        if "Complex Repairs" in section:
            return RAGResult(
                question=question,
                found=False,
                answer=self.UNKNOWN_HANDOFF_MSG,
                matched_sources=[section],
                requires_human_handoff=True,
            )

        matched_lines = self._pick_relevant_lines(top_doc.page_content, question)
        return RAGResult(
            question=question,
            found=True,
            answer=matched_lines,
            matched_sources=[section],
            requires_human_handoff=False,
        )

    @staticmethod
    def _is_mock_llm(llm: BaseChatModel) -> bool:
        return getattr(llm, "_llm_type", "") == "mock-rule-chat-model"

    def _pick_relevant_lines(self, content: str, question: str) -> str:
        q_tokens = self._tokenize(question)
        lines = [ln.strip("- ").strip() for ln in content.splitlines()[1:] if ln.strip()]
        scored = [(len(q_tokens & self._tokenize(ln)), ln) for ln in lines]
        best_score = max((s for s, _ in scored), default=0)
        if best_score > 0:
            best = [ln for s, ln in scored if s == best_score]
            return " ".join(best[:2])
        return lines[0] if lines else ""
