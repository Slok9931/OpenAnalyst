from datetime import datetime
from uuid import UUID

from pydantic import BaseModel


class DatasetUploadResponse(BaseModel):
    id: UUID
    name: str
    original_filename: str
    file_format: str
    file_size_bytes: int
    row_count: int
    column_count: int
    created_at: datetime
