from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.data.assumptions import Assumption
from app.data.query_runner import QueryResult
from app.data.sql_validator import MAX_SQL_CHARS
from app.data.tables import MAX_OTHER_TABLES, Tables
from app.data.visualization import Visualization
from app.llm.text_to_sql import MAX_QUESTION_CHARS
from app.schemas.provider import ProviderSelection


class AskRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question: str = Field(min_length=1, max_length=MAX_QUESTION_CHARS, pattern=r"\S")
    provider: ProviderSelection
    # A larger model to ask if the first one fails or is unsure.
    fallback: ProviderSelection | None = None
    conversation_id: UUID | None = None
    # Other datasets that the answer may join with this one.
    also: list[UUID] = Field(default=[], max_length=MAX_OTHER_TABLES)


class CompareRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question: str = Field(min_length=1, max_length=MAX_QUESTION_CHARS, pattern=r"\S")
    providers: list[ProviderSelection] = Field(min_length=2, max_length=4)


class QueryRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    sql: str = Field(min_length=1, max_length=MAX_SQL_CHARS)
    tables: Tables | None = (
        None  # The other tables of the query, by name, as the answer listed them.
    )


class QueryResponse(BaseModel):
    sql: str
    result: QueryResult
    chart: Visualization
    assumptions: list[Assumption] = []
