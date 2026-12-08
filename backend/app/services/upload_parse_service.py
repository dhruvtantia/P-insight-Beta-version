"""
Upload parse service.

Owns the parse/preview contract for the upload wizard. It performs no database
writes and has no side effects.
"""

from uuid import uuid4

from app.ingestion.column_detector import REQUIRED_FIELDS, OPTIONAL_FIELDS, detect_columns
from app.ingestion.normalizer import missing_optional_columns, normalize_to_holdings, preview_rows
from app.schemas.upload import ParseResponse
from app.services.upload_file_utils import (
    UploadServiceError, compute_source_digest, load_dataframe_from_upload, reject_duplicate_holdings,
)


async def parse_upload_file(filename: str | None, content: bytes) -> ParseResponse:
    df = load_dataframe_from_upload(filename, content)
    if df.empty or len(df.columns) == 0:
        raise UploadServiceError(422, "The uploaded file is empty.")

    col_names = list(df.columns)
    result = detect_columns(col_names)
    if all(result.mapping[field] is not None for field in REQUIRED_FIELDS):
        holdings, _ = normalize_to_holdings(df, result.mapping)
        reject_duplicate_holdings(holdings)

    return ParseResponse(
        column_names=col_names,
        detected_mapping=result.mapping,
        ambiguous_fields=result.ambiguous_fields,
        high_confidence=result.confidence,
        preview_rows=preview_rows(df, result.mapping, n=6),
        row_count=len(df),
        source_digest=compute_source_digest(content),
        import_command_id=uuid4().hex,
        missing_optional=missing_optional_columns(result.mapping),
        required_fields=sorted(REQUIRED_FIELDS),
        optional_fields=sorted(OPTIONAL_FIELDS),
    )
