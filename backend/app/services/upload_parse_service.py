"""
Upload parse service.

Owns the parse/preview contract for the upload wizard. It performs no database
writes and has no side effects.
"""

from uuid import uuid4

from app.ingestion.column_detector import REQUIRED_FIELDS, OPTIONAL_FIELDS, detect_columns
from app.ingestion.normalizer import classify_import_row, missing_optional_columns, preview_rows
from app.schemas.upload import ParseResponse
from app.schemas.upload_v2 import RejectedRow, WarningRow
from app.services.upload_file_utils import (
    UploadServiceError, compute_source_digest, parse_column_mapping,
    reject_duplicate_holdings, validate_column_mapping,
)
from app.services.upload_parser import load_dataframe_isolated


async def parse_upload_file(
    filename: str | None, content: bytes, column_mapping: str | None = None,
) -> ParseResponse:
    df = await load_dataframe_isolated(filename, content)
    if df.empty or len(df.columns) == 0:
        raise UploadServiceError(422, "The uploaded file is empty.")

    col_names = list(df.columns)
    result = detect_columns(col_names)
    mapping = parse_column_mapping(column_mapping) if column_mapping is not None else result.mapping
    if column_mapping is not None:
        validate_column_mapping(mapping, col_names)

    rows_valid = rows_valid_with_warning = rows_invalid = None
    rejected_rows: list[RejectedRow] = []
    warning_rows: list[WarningRow] = []
    if all(mapping.get(field) is not None for field in REQUIRED_FIELDS):
        holdings = []
        rows_valid = rows_valid_with_warning = rows_invalid = 0
        for index, raw in df.iterrows():
            classified = classify_import_row(raw, mapping)
            if classified.holding is None:
                rows_invalid += 1
                if len(rejected_rows) < 20:
                    rejected_rows.append(RejectedRow(
                        row_index=int(index), raw_ticker=classified.raw_ticker,
                        reasons=list(classified.errors),
                    ))
            else:
                holdings.append(classified.holding)
                if classified.warnings:
                    rows_valid_with_warning += 1
                    if len(warning_rows) < 20:
                        warning_rows.append(WarningRow(
                            row_index=int(index), ticker=classified.holding.ticker,
                            warnings=list(classified.warnings),
                        ))
                else:
                    rows_valid += 1
        reject_duplicate_holdings(holdings)

    return ParseResponse(
        column_names=col_names,
        detected_mapping=mapping,
        ambiguous_fields=result.ambiguous_fields,
        high_confidence=result.confidence,
        preview_rows=preview_rows(df, mapping, n=6),
        row_count=len(df),
        rows_valid=rows_valid,
        rows_valid_with_warning=rows_valid_with_warning,
        rows_invalid=rows_invalid,
        rejected_rows=rejected_rows,
        warning_rows=warning_rows,
        source_digest=compute_source_digest(content),
        import_command_id=uuid4().hex,
        missing_optional=missing_optional_columns(mapping),
        required_fields=sorted(REQUIRED_FIELDS),
        optional_fields=sorted(OPTIONAL_FIELDS),
    )
