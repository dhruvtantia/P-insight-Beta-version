"""
Shared upload file validation and dataframe loading.

Endpoint handlers should not duplicate file-size checks, extension checks, temp
file handling, or "could not read file" error normalization.
"""

from __future__ import annotations

import csv
import json
from hashlib import sha256
import re
import tempfile
from io import BytesIO, StringIO
from pathlib import Path
from zipfile import BadZipFile, ZIP_DEFLATED, ZIP_STORED, ZipFile

import pandas as pd
from fastapi import UploadFile
from openpyxl import load_workbook
from pydantic import TypeAdapter

from app.core.config import settings
from app.core.public_errors import FailureReason
from app.ingestion.column_detector import OPTIONAL_FIELDS, REQUIRED_FIELDS
from app.ingestion.normalizer import read_file_as_dataframe
from app.ingestion.excel_formats import supported_excel_format
from app.ingestion.metadata import validate_source_filename
from app.schemas.portfolio import HoldingBase

ALLOWED_EXTENSIONS = {".csv", ".xlsx"}
_COLUMN_MAPPING = TypeAdapter(dict[str, str | None])
_SOURCE_DIGEST = re.compile(r"[0-9a-f]{64}\Z")


class UploadServiceError(Exception):
    """Typed service error that endpoints convert into HTTPException."""

    def __init__(self, status_code: int, detail: str):
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


_MAX_MAPPING_BYTES = 32 * 1024


class _DuplicateMappingKey(ValueError):
    pass


def _unique_mapping_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise _DuplicateMappingKey
        result[key] = value
    return result


def parse_column_mapping(value: str) -> dict[str, str | None]:
    if len(value) > _MAX_MAPPING_BYTES:
        raise UploadServiceError(413, "Column mapping exceeds the 32768-byte limit.")
    try:
        if len(value.encode("utf-8")) > _MAX_MAPPING_BYTES:
            raise UploadServiceError(413, "Column mapping exceeds the 32768-byte limit.")
        decoded = json.loads(value, object_pairs_hook=_unique_mapping_pairs)
        return _COLUMN_MAPPING.validate_python(decoded, strict=True)
    except _DuplicateMappingKey:
        raise UploadServiceError(422, "Invalid column_mapping JSON: duplicate field names.") from None
    except (ValueError, RecursionError):
        raise UploadServiceError(
            422, "Invalid column_mapping JSON: expected an object mapping fields to column names or null."
        ) from None


def validate_column_mapping(mapping: dict[str, str | None], columns: list[str]) -> None:
    allowed_fields = REQUIRED_FIELDS | OPTIONAL_FIELDS
    unknown_fields = sorted(mapping.keys() - allowed_fields)
    if unknown_fields:
        raise UploadServiceError(422, f"Unknown mapped fields: {len(unknown_fields)} unsupported field(s).")

    missing_required = sorted(field for field in REQUIRED_FIELDS if not mapping.get(field))
    if missing_required:
        raise UploadServiceError(422, f"Required columns are not mapped: {missing_required}.")

    unknown_columns = sorted({name for name in mapping.values() if name is not None} - set(columns))
    if unknown_columns:
        fields = sorted(field for field, name in mapping.items() if name in unknown_columns)
        raise UploadServiceError(
            422, f"Mapped columns are not in the file. Check fields: {', '.join(fields)}."
        )

    selected_columns = [name for name in mapping.values() if name is not None]
    if len(selected_columns) != len(set(selected_columns)):
        raise UploadServiceError(422, "A file column cannot be mapped to more than one field.")


def compute_source_digest(content: bytes) -> str:
    return sha256(content).hexdigest()


def verify_preview_digest(content: bytes, digest: str | None) -> None:
    if digest is None:
        return  # Legacy clients remain compatible until the canonical command is required.
    if not _SOURCE_DIGEST.fullmatch(digest):
        raise UploadServiceError(422, "Invalid source digest.")
    if compute_source_digest(content) != digest:
        raise UploadServiceError(409, "The file changed after preview. Parse it again before confirming.")


def validate_import_command_id(value: str | None) -> None:
    if value is not None and not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}", value):
        raise UploadServiceError(422, "Invalid import command ID.")


def reject_duplicate_holdings(holdings: list[HoldingBase]) -> None:
    seen: set[str] = set()
    duplicates: set[str] = set()
    for holding in holdings:
        if holding.ticker in seen:
            duplicates.add(holding.ticker)
        seen.add(holding.ticker)
    if duplicates:
        examples = ", ".join(sorted(duplicates)[:10])
        raise UploadServiceError(
            422,
            f"Duplicate ticker(s) in upload: {examples}. Combine positions before importing.",
        )


def upload_filename(filename: str | None) -> str:
    return filename or "upload"


def validate_upload_filename(filename: str | None) -> str:
    try:
        validate_source_filename(filename or "")
    except ValueError as exc:
        raise UploadServiceError(422, "Invalid upload filename metadata.") from exc
    suffix = Path(filename or "").suffix.lower()
    if suffix not in ALLOWED_EXTENSIONS:
        raise UploadServiceError(
            422,
            f"Unsupported file type '{suffix}'. Allowed: {sorted(ALLOWED_EXTENSIONS)}",
        )
    return suffix


async def read_bounded_upload(file: UploadFile) -> bytes:
    validate_upload_filename(file.filename)
    limit = settings.UPLOAD_MAX_FILE_BYTES
    chunks: list[bytes] = []
    total = 0
    while chunk := await file.read(min(1024 * 1024, limit - total + 1)):
        total += len(chunk)
        if total > limit:
            raise UploadServiceError(413, f"File too large. Maximum allowed size is {limit} bytes.")
        chunks.append(chunk)
    return b"".join(chunks)


def _check_table_size(rows: int, columns: int, cells: int) -> None:
    if rows > settings.UPLOAD_MAX_ROWS:
        raise UploadServiceError(413, "Upload exceeds the row limit.")
    if columns > settings.UPLOAD_MAX_COLUMNS:
        raise UploadServiceError(413, "Upload exceeds the column limit.")
    if cells > settings.UPLOAD_MAX_CELLS:
        raise UploadServiceError(413, "Upload exceeds the cell limit.")


def _validate_header_names(values: list[object]) -> None:
    names = [value.strip() if isinstance(value, str) else "" for value in values]
    if any(len(name) > settings.UPLOAD_MAX_HEADER_CHARACTERS for name in names):
        raise UploadServiceError(413, "Upload exceeds the column-name length limit.")
    if not names or any(not name for name in names) or len(names) != len(set(names)):
        raise UploadServiceError(422, "Column names must be unique, nonempty text after trimming.")


def _check_csv_size(content: bytes) -> None:
    try:
        reader = csv.reader(StringIO(content.decode("utf-8-sig"), newline=""), strict=True)
        header_seen = False
        columns = 0
        header: list[str] = []
        inconsistent_width = False
        contains_nul = False
        rows = 0
        cells = 0
        for row in reader:
            contains_nul |= any("\x00" in cell for cell in row)
            if not header_seen:
                columns = len(row)
                header = row
                header_seen = True
            else:
                rows += 1
                inconsistent_width |= bool(row) and len(row) != columns
            cells += len(row)
            _check_table_size(rows, max(columns, len(row)), cells)
        _validate_header_names(header)
        if contains_nul:
            raise UploadServiceError(422, "Upload contains unsupported NUL characters.")
        if inconsistent_width:
            raise UploadServiceError(422, "CSV rows must have the same number of cells as the header.")
    except (UnicodeDecodeError, csv.Error) as exc:
        raise UploadServiceError(422, FailureReason.FILE_READ.value) from exc


def _reject_xlsx_formulas(cells) -> None:
    for cell in cells:
        if cell.data_type == "f":
            raise UploadServiceError(
                422, f"Excel formulas are not supported at {cell.coordinate}. "
                "Replace formulas with values before uploading.",
            )


def _check_xlsx_archive(content: bytes) -> None:
    """Validate every ZIP member, including parts ignored by the workbook reader."""
    try:
        with ZipFile(BytesIO(content)) as archive:
            members = archive.infolist()
            if len(members) > settings.UPLOAD_MAX_ARCHIVE_MEMBERS:
                raise UploadServiceError(413, "Upload exceeds the workbook member limit.")
            if sum(member.file_size for member in members) > settings.UPLOAD_MAX_EXPANDED_BYTES:
                raise UploadServiceError(413, "Upload exceeds the expanded workbook limit.")
            names: set[str] = set()
            for member in members:
                name = member.filename
                parts = name.removesuffix('/').split('/')
                if (
                    name in names or member.orig_filename != name
                    or any(part in ('', '.', '..') for part in parts)
                    or '\\' in name or ':' in name
                    or any(ord(char) < 32 or ord(char) == 127 for char in name)
                    or member.flag_bits & (0x1 | 0x40)
                    or member.compress_type not in (ZIP_STORED, ZIP_DEFLATED)
                    or (member.is_dir() and member.file_size != 0)
                ):
                    raise BadZipFile('Unsupported workbook archive metadata')
                names.add(name)

            expanded = 0
            for member in members:
                # Read by ZipInfo, never by an ambiguous name, without extracting
                # files or retaining expanded payloads. EOF verifies each CRC.
                with archive.open(member) as stream:
                    member_bytes = 0
                    while chunk := stream.read(min(
                        64 * 1024, settings.UPLOAD_MAX_EXPANDED_BYTES - expanded + 1,
                    )):
                        expanded += len(chunk)
                        member_bytes += len(chunk)
                        if expanded > settings.UPLOAD_MAX_EXPANDED_BYTES:
                            raise UploadServiceError(413, "Upload exceeds the expanded workbook limit.")
                    if member_bytes != member.file_size:
                        raise BadZipFile('Invalid workbook member size')
    except UploadServiceError:
        raise
    except Exception as exc:
        raise UploadServiceError(422, FailureReason.FILE_READ.value) from exc


def _check_xlsx_size(content: bytes) -> None:
    _check_xlsx_archive(content)
    try:
        workbook = load_workbook(BytesIO(content), read_only=True, data_only=False)
    except Exception as exc:
        raise UploadServiceError(422, FailureReason.FILE_READ.value) from exc
    try:
        if len(workbook.sheetnames) != 1 or len(workbook.worksheets) != 1:
            raise UploadServiceError(422, "Upload one worksheet at a time.")
        sheet = workbook.worksheets[0]
        sheet_rows = sheet.max_row
        sheet_columns = sheet.max_column
        if sheet_rows is None or sheet_columns is None:
            raise UploadServiceError(422, FailureReason.FILE_READ.value)
        _check_table_size(max(sheet_rows - 1, 0), sheet_columns, sheet_rows * sheet_columns)
        # A producer can understate dimensions. Scan a bounded acceptance grid
        # independently of that metadata so accepted cells cannot hide styles.
        sheet.reset_dimensions()
        # Stream actual rows/columns and stop on the first observed limit breach.
        # An explicit iteration endpoint could hide sparse uncached formulas.
        rows = sheet.iter_rows(min_row=1)
        header_cells = next(rows, ())
        header_width = max(sheet_columns, len(header_cells))
        _check_table_size(0, header_width, header_width)
        _reject_xlsx_formulas(header_cells)
        _validate_header_names([cell.value for cell in header_cells[:header_width]])
        observed_columns = header_width
        for row_number, cells in enumerate(rows, start=2):
            observed_columns = max(observed_columns, len(cells))
            _check_table_size(row_number - 1, observed_columns, row_number * observed_columns)
            _reject_xlsx_formulas(cells)
            if observed_columns > header_width:
                raise UploadServiceError(422, "Every populated worksheet column must have a header.")
            for cell in cells:
                if cell.value is not None and not supported_excel_format(cell.number_format):
                    raise UploadServiceError(
                        422, f"Unsupported Excel cell format at {cell.coordinate}. "
                        "Use General, supported numeric/date, or simple INR formatting.",
                    )
    except UploadServiceError:
        raise
    except Exception as exc:
        raise UploadServiceError(422, FailureReason.FILE_READ.value) from exc
    finally:
        workbook.close()


def load_dataframe_from_upload(filename: str | None, content: bytes) -> pd.DataFrame:
    suffix = validate_upload_filename(filename)
    if len(content) > settings.UPLOAD_MAX_FILE_BYTES:
        raise UploadServiceError(
            413,
            f"File too large. Maximum allowed size is {settings.UPLOAD_MAX_FILE_BYTES} bytes.",
        )
    if suffix == ".csv":
        _check_csv_size(content)
    else:
        _check_xlsx_size(content)

    tmp = tempfile.NamedTemporaryFile(delete=False, suffix=suffix)
    try:
        tmp.write(content)
        tmp.flush()
        tmp_path = Path(tmp.name)
    finally:
        tmp.close()

    try:
        dataframe = read_file_as_dataframe(tmp_path)
        rows, columns = dataframe.shape
        _check_table_size(rows, columns, (rows + 1) * columns)
        _validate_header_names(list(dataframe.columns))
        return dataframe
    except UploadServiceError:
        raise
    except Exception as exc:
        raise UploadServiceError(422, FailureReason.FILE_READ.value) from exc
    finally:
        tmp_path.unlink(missing_ok=True)
