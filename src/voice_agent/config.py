from __future__ import annotations

import os
from functools import lru_cache
from typing import Any, Literal

from langchain_core.callbacks import CallbackManagerForLLMRun
from langchain_core.embeddings import Embeddings
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.runnables import RunnableLambda
from pydantic import BaseModel
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings loaded from environment variables or .env file."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    llm_provider: Literal["openai", "google", "groq"] = "openai"
    llm_model: str | None = None
    llm_timeout_seconds: int = 15
    llm_max_retries: int = 1
    openai_api_key: str | None = None
    google_api_key: str | None = None
    groq_api_key: str | None = None
    use_mock_llm: bool = False

    langsmith_tracing: bool = True
    langsmith_endpoint: str = "https://api.smith.langchain.com"
    langsmith_api_key: str | None = None
    langsmith_workspace_id: str | None = None
    langsmith_project: str = "shramii-voice-ai-agent"

    database_url: str = "postgresql://postgres:postgres@localhost:5432/shramii_voice_agent"
    mongodb_uri: str = "mongodb://localhost:27017"
    mongodb_db_name: str = "shramii_voice_agent"


class FailingChatModel(BaseChatModel):
    """Chat model stub that raises deterministically to capture LangSmith error traces."""

    error_message: str = "Simulated LLM failure for LangSmith error trace verification"

    @property
    def _llm_type(self) -> str:
        return "failing-chat-model"

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: CallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> ChatResult:
        raise RuntimeError(self.error_message)

    def with_structured_output(self, schema: type[BaseModel], **kwargs: Any) -> Any:
        def _fail(_input: Any) -> BaseModel:
            raise RuntimeError(self.error_message)

        return RunnableLambda(_fail)


class MockRuleChatModel(BaseChatModel):
    """Offline LangChain BaseChatModel used only in unit tests when USE_MOCK_LLM=true."""

    @property
    def _llm_type(self) -> str:
        return "mock-rule-chat-model"

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: CallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> ChatResult:
        last_text = str(messages[-1].content) if messages else ""
        reply = f"Mock acknowledgement for: {last_text[:80]}"
        return ChatResult(generations=[ChatGeneration(message=AIMessage(content=reply))])

    def with_structured_output(self, schema: type[BaseModel], **kwargs: Any) -> Any:
        from voice_agent.agents.detail_agent import heuristic_extract_details

        def _parse(prompt_value: Any) -> BaseModel:
            if hasattr(prompt_value, "to_messages"):
                msgs = prompt_value.to_messages()
                raw = str(msgs[-1].content) if msgs else ""
            elif isinstance(prompt_value, dict):
                raw = str(prompt_value.get("user_utterance", ""))
            else:
                raw = str(prompt_value)
            if "Customer reply:" in raw:
                raw = raw.split("Customer reply:", 1)[1].strip()
            extracted = heuristic_extract_details(raw)
            return schema.model_validate(extracted.model_dump())

        return RunnableLambda(_parse)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached runtime settings."""
    return Settings()


def configure_langsmith(settings: Settings | None = None) -> None:
    """Export LangSmith tracing environment variables for LangChain/LangGraph runs."""
    cfg = settings or get_settings()
    if cfg.langsmith_tracing and cfg.langsmith_api_key:
        os.environ["LANGSMITH_TRACING"] = "true"
        os.environ["LANGCHAIN_TRACING_V2"] = "true"
        os.environ["LANGSMITH_ENDPOINT"] = cfg.langsmith_endpoint
        os.environ["LANGCHAIN_ENDPOINT"] = cfg.langsmith_endpoint
        os.environ["LANGSMITH_API_KEY"] = cfg.langsmith_api_key
        os.environ["LANGCHAIN_API_KEY"] = cfg.langsmith_api_key
        os.environ["LANGSMITH_PROJECT"] = cfg.langsmith_project
        os.environ["LANGCHAIN_PROJECT"] = cfg.langsmith_project
        if cfg.langsmith_workspace_id:
            os.environ["LANGSMITH_WORKSPACE_ID"] = cfg.langsmith_workspace_id
    else:
        os.environ.setdefault("LANGSMITH_TRACING", "false")


def build_chat_model(settings: Settings | None = None, force_error: bool = False) -> BaseChatModel:
    """Construct the configured LangChain chat model (OpenAI, Gemini, Groq, or test mock)."""
    if force_error:
        return FailingChatModel()

    cfg = settings or get_settings()
    if cfg.use_mock_llm:
        return MockRuleChatModel()

    if cfg.llm_provider == "openai":
        if not cfg.openai_api_key:
            raise ValueError("OPENAI_API_KEY is not set; configure .env or set USE_MOCK_LLM=true")
        from langchain_openai import ChatOpenAI

        return ChatOpenAI(
            model=cfg.llm_model or "gpt-4o-mini",
            api_key=cfg.openai_api_key,
            temperature=0,
            request_timeout=cfg.llm_timeout_seconds,
            max_retries=cfg.llm_max_retries,
        )

    if cfg.llm_provider == "google":
        if not cfg.google_api_key:
            raise ValueError("GOOGLE_API_KEY is not set; configure .env or set USE_MOCK_LLM=true")
        from langchain_google_genai import ChatGoogleGenerativeAI

        return ChatGoogleGenerativeAI(
            model=cfg.llm_model or "gemini-3.5-flash-lite",
            google_api_key=cfg.google_api_key,
            timeout=cfg.llm_timeout_seconds,
            max_retries=cfg.llm_max_retries,
        )

    if cfg.llm_provider == "groq":
        if not cfg.groq_api_key:
            raise ValueError("GROQ_API_KEY is not set; configure .env or set USE_MOCK_LLM=true")
        from langchain_groq import ChatGroq

        return ChatGroq(
            model=cfg.llm_model or "llama-3.3-70b-versatile",
            api_key=cfg.groq_api_key,
            temperature=0,
            request_timeout=cfg.llm_timeout_seconds,
            max_retries=cfg.llm_max_retries,
        )

    raise ValueError(f"Unsupported LLM provider: {cfg.llm_provider}")


def build_embeddings(settings: Settings | None = None) -> Embeddings | None:
    """Construct provider embeddings when available, or None for hybrid offline retrieval."""
    cfg = settings or get_settings()
    if cfg.use_mock_llm:
        return None

    if cfg.llm_provider == "openai" and cfg.openai_api_key:
        from langchain_openai import OpenAIEmbeddings

        return OpenAIEmbeddings(model="text-embedding-3-small", api_key=cfg.openai_api_key)

    if cfg.llm_provider == "google" and cfg.google_api_key:
        from langchain_google_genai import GoogleGenerativeAIEmbeddings

        return GoogleGenerativeAIEmbeddings(
            model="models/gemini-embedding-001",
            google_api_key=cfg.google_api_key,
        )

    return None
