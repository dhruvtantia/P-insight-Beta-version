"""A closed set of XLSX display formats for the bounded import contract.

Validation never converts values. Unapproved literals, scaling, percentages,
conditions and currency labels fail closed rather than being interpreted.
"""
import re

from openpyxl.styles.numbers import BUILTIN_FORMATS

_MAX_FORMAT_CHARACTERS = 128
_BUILTIN_IDS = (
    0, 1, 2, 3, 4, 11, 12, 13, 37, 38, 39, 40, 41, 43, 48, 49,
    *range(14, 23), 45, 46, 47,
)
_SUPPORTED = {BUILTIN_FORMATS[number] for number in _BUILTIN_IDS} | {
    'yyyy-mm-dd', 'yyyy-mm-dd h:mm:ss', 'yyyy-mm-dd hh:mm:ss',
    'yyyy-mm-dd"T"hh:mm:ss', 'dd/mm/yyyy', 'dd-mm-yyyy', 'd/m/yyyy', 'd-m-yyyy',
    'dd-mmm-yyyy', 'd-mmm-yyyy', 'dd mmm yyyy', 'd mmm yyyy',
    'dd mmmm yyyy', 'd mmmm yyyy', 'mmm d, yyyy', 'mmmm d, yyyy',
    'dd/mm/yyyy h:mm:ss', 'dd/mm/yyyy hh:mm:ss',
    'dd-mm-yyyy h:mm:ss', 'dd-mm-yyyy hh:mm:ss',
}
_SUPPORTED = {code.lower() for code in _SUPPORTED}
_NUMBER = re.compile(r'(?:0|#,##0|#,##,##0|##,##,##0)(?:\.0{1,10})?(?:[Ee][+-]0{1,3})?')
_INR_PREFIX = re.compile(
    r'^(?:₹|"₹"|"INR\s*"|"Rs\.?\s*"|\[\$(?:₹|INR|Rs\.?)-[A-Za-z0-9-]+\])\s*',
    re.IGNORECASE,
)


def supported_excel_format(code: str) -> bool:
    if not isinstance(code, str) or len(code) > _MAX_FORMAT_CHARACTERS:
        return False
    if code.lower() in _SUPPORTED or _NUMBER.fullmatch(code):
        return True
    prefix = _INR_PREFIX.match(code)
    return bool(prefix and _NUMBER.fullmatch(code[prefix.end():]))
