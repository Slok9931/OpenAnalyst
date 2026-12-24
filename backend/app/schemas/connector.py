from pydantic import BaseModel, ConfigDict, Field

from app.connectors.databases import DatabaseConnection, TableInfo


class TableListResponse(BaseModel):
    tables: list[TableInfo]


class DatabaseImport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    connection: DatabaseConnection
    schema_name: str = Field(min_length=1, max_length=128)
    table: str = Field(min_length=1, max_length=128)


class SheetImport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    url: str = Field(min_length=1, max_length=2000)
