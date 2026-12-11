"""Streaming XML/coordinate checks before the workbook reader allocates cells.

No tree is constructed and no entity declarations or external resources are
accepted. Limits apply to ignored XML parts as well as the imported worksheet.
"""
import re
from posixpath import basename, dirname, join, normpath
from xml.parsers import expat

from app.core.config import settings
from app.core.public_errors import FailureReason
from app.ingestion.errors import UploadServiceError
from app.ingestion.numeric import parse_numeric
from app.ingestion.dates import parse_date

_WORKBOOK_TYPES = {
    'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml',
    'application/vnd.openxmlformats-officedocument.spreadsheetml.template.main+xml',
}
_REL_ID = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships}id'


def _invalid():
    raise UploadServiceError(422, FailureReason.FILE_READ.value)


def _worksheet_target(source_part, target):
    if not target or '\\' in target or ':' in target or target.startswith('//'):
        _invalid()
    resolved = normpath(target[1:] if target.startswith('/') else join(dirname(source_part), target))
    if resolved in ('.', '..') or resolved.startswith(('../', '/')) or resolved.lower().endswith('.rels'):
        _invalid()
    return resolved


class WorkbookXMLBudget:
    def __init__(self):
        self.elements = 0
        self.numbers: dict[str, str] = {}
        self.worksheets = 0
        self.worksheet_parts: set[str] = set()
        self.xml_parts: set[str] = set()
        self.overridden_parts: set[str] = set()
        self.xml_extensions: set[str] = set()
        self.workbook_parts: set[str] = set()
        self.relationships: dict[tuple[str, str], tuple[str, str]] = {}
        self.sheets: list[tuple[str, str]] = []

    def validate_sheets(self, names):
        if not self.worksheet_parts.issubset(names):
            _invalid()
        for workbook, identity in self.sheets:
            relation = self.relationships.get((workbook, identity))
            if relation is None or not relation[1].endswith('/worksheet'):
                _invalid()
            if _worksheet_target(workbook, relation[0]) not in self.worksheet_parts:
                _invalid()


class WorkbookXMLInspector:
    def __init__(self, name, budget, check_grid):
        self.budget = budget
        self.check_grid = check_grid
        self.part_name = name
        self.workbook = name in budget.workbook_parts or name == 'xl/workbook.xml'
        self.relationship_source = (
            join(dirname(dirname(name)), basename(name)[:-5])
            if basename(dirname(name)) == '_rels' and name.endswith('.rels') else None
        )
        self.worksheet = name in budget.worksheet_parts or (
            name.startswith('xl/worksheets/') and name.endswith('.xml')
        )
        if self.worksheet:
            budget.worksheets += 1
            if budget.worksheets > settings.UPLOAD_MAX_WORKSHEETS:
                raise UploadServiceError(422, 'Upload one worksheet at a time.')
        self.stack = []
        self.row = self.column = self.max_column = 0
        self.cell = None
        self.value = None
        self.value_seen = False
        self.default_style_seen = False
        self.parser = expat.ParserCreate(namespace_separator='}')
        self.parser.StartElementHandler = self.start
        self.parser.EndElementHandler = self.end
        self.parser.CharacterDataHandler = self.text
        self.parser.StartDoctypeDeclHandler = lambda *args: _invalid()
        self.parser.EntityDeclHandler = lambda *args: _invalid()
        self.parser.ExternalEntityRefHandler = lambda *args: _invalid()
        self.parser.XmlDeclHandler = self.declaration

    def declaration(self, version, encoding, standalone):
        if encoding and encoding.lower().replace('-', '') not in ('utf8', 'usascii'):
            _invalid()

    def start(self, qualified, attrs):
        tag = qualified.rsplit('}', 1)[-1]
        self.stack.append(tag)
        if len(self.stack) == 1:
            expected = ('worksheet' if self.worksheet else 'workbook' if self.workbook
                        else 'Types' if self.part_name == '[Content_Types].xml'
                        else 'Relationships' if self.relationship_source is not None else None)
            if expected is not None and tag != expected:
                _invalid()
        self.budget.elements += 1
        if len(self.stack) > settings.UPLOAD_MAX_XML_DEPTH or self.budget.elements > settings.UPLOAD_MAX_XML_ELEMENTS:
            raise UploadServiceError(413, 'Upload exceeds the workbook XML complexity limit.')
        if len(attrs) > 64 or any(len(value) > 8192 for value in attrs.values()):
            raise UploadServiceError(413, 'Upload exceeds the workbook XML attribute limit.')
        if tag == 'Relationship' and attrs.get('TargetMode', '').lower() == 'external':
            _invalid()
        if self.part_name == '[Content_Types].xml':
            content_type = attrs.get('ContentType', '')
            if tag == 'Override':
                part = attrs.get('PartName', '')
                if not part.startswith('/'):
                    _invalid()
                self.budget.overridden_parts.add(part[1:])
                if content_type.lower().endswith(('+xml', '/xml')):
                    self.budget.xml_parts.add(part[1:])
                if content_type in _WORKBOOK_TYPES:
                    self.budget.workbook_parts.add(part[1:])
            elif tag == 'Default' and content_type.lower().endswith(('+xml', '/xml')):
                self.budget.xml_extensions.add(attrs.get('Extension', '').lower())
        if tag == 'Relationship' and self.relationship_source is not None:
            target, kind, identity = (attrs.get(key, '') for key in ('Target', 'Type', 'Id'))
            if (len(self.stack) != 2 or self.stack[-2] != 'Relationships' or not identity
                    or (self.relationship_source, identity) in self.budget.relationships):
                _invalid()
            self.budget.relationships[self.relationship_source, identity] = target, kind
            if kind.endswith('/worksheet'):
                self.budget.worksheet_parts.add(_worksheet_target(self.relationship_source, target))
        if self.workbook and tag == 'sheet':
            identity = attrs.get(_REL_ID)
            if len(self.stack) != 3 or self.stack[-2] != 'sheets' or not identity:
                _invalid()
            self.budget.sheets.append((self.part_name, identity))
            if len(self.budget.sheets) > settings.UPLOAD_MAX_WORKSHEETS:
                raise UploadServiceError(422, 'Upload one worksheet at a time.')
        if any(word in attrs.get('ContentType', '').lower() for word in ('macroenabled', 'vbaproject')):
            _invalid()
        if tag == 'Relationship' and any(word in attrs.get('Type', '').lower() for word in ('vbaproject', 'externallink')):
            _invalid()
        if tag == 'workbookPr' and attrs.get('date1904', '0').lower() not in ('0', 'false'):
            raise UploadServiceError(422, 'Use calendar dates or a workbook with the 1900 date system.')
        if tag == 'xf' and self.stack[-2:-1] == ['cellStyleXfs']:
            if not self.default_style_seen and attrs.get('numFmtId', '0') != '0':
                raise UploadServiceError(422, 'Unsupported Excel default number format. Use General.')
            self.default_style_seen = True
        if tag == 'cellStyle' and attrs.get('builtinId') == '0' and attrs.get('xfId', '0') != '0':
            raise UploadServiceError(422, 'Unsupported Excel default style. Use the standard Normal style.')
        if not self.worksheet:
            return
        if tag in ('conditionalFormatting', 'mergeCells'):
            raise UploadServiceError(422, 'Merged cells and conditional formatting are not supported. Upload a plain values table.')
        if tag == 'col' and attrs.get('style', '0') != '0':
            raise UploadServiceError(422, 'Excel column styles are not supported. Apply supported formats to cells.')
        if tag == 'row':
            position = attrs.get('r', '')
            if not re.fullmatch(r'[1-9][0-9]*', position):
                _invalid()
            if len(position) > 7:
                raise UploadServiceError(413, 'Upload exceeds the row limit.')
            number = int(position)
            self.check_grid(number - 1, max(self.max_column, 1), number * max(self.max_column, 1))
            if number <= self.row or self.stack[-2:-1] != ['sheetData']:
                _invalid()
            if attrs.get('s', '0') != '0' or attrs.get('customFormat', '0').lower() not in ('0', 'false'):
                raise UploadServiceError(422, 'Excel row styles are not supported. Apply supported formats to cells.')
            self.row, self.column = number, 0
        elif tag == 'c':
            coordinate = attrs.get('r', '')
            match = re.fullmatch(r'([A-Z]+)([1-9][0-9]*)', coordinate, flags=re.ASCII)
            if not match or self.stack[-2:-1] != ['row']:
                _invalid()
            letters, number = match.groups()
            if len(letters) > 3:
                raise UploadServiceError(413, 'Upload exceeds the column limit.')
            if len(number) > 7:
                raise UploadServiceError(413, 'Upload exceeds the row limit.')
            column = 0
            for char in letters:
                column = column * 26 + ord(char) - 64
            self.max_column = max(column, self.max_column)
            self.check_grid(int(number) - 1, self.max_column, int(number) * self.max_column)
            if int(number) != self.row or column <= self.column:
                _invalid()
            self.column = column
            self.cell = (coordinate, attrs.get('t', 'n'))
            self.value_seen = False
        elif tag == 'f':
            coordinate = self.cell[0] if self.cell else 'unknown cell'
            raise UploadServiceError(422, f'Excel formulas are not supported at {coordinate}. Replace formulas with values before uploading.')
        elif tag == 'v' and self.cell:
            if self.value_seen:
                _invalid()
            self.value_seen = True
            if self.cell[1] in ('n', 'd'):
                self.value = ''

    def text(self, value):
        if self.value is not None:
            self.value += value
            if len(self.value) > 128:
                _invalid()

    def end(self, qualified):
        tag = qualified.rsplit('}', 1)[-1]
        if tag == 'v' and self.value is not None:
            value = self.value.strip()
            if self.cell[1] == 'd':
                if parse_date(value) is None:
                    raise UploadServiceError(422, f'Invalid native Excel calendar date at {self.cell[0]}. Use YYYY-MM-DD text.')
            elif value and parse_numeric(value) is None:
                raise UploadServiceError(422, f'Excel numeric precision cannot be preserved at {self.cell[0]}. Supply the exact value as text.')
            if value and self.cell[1] == 'n':
                self.budget.numbers[self.cell[0]] = value
            self.value = None
        if tag == 'c':
            self.cell = None
        self.stack.pop()

    def feed(self, chunk, *, final=False):
        try:
            self.parser.Parse(chunk, final)
        except expat.ExpatError:
            _invalid()
