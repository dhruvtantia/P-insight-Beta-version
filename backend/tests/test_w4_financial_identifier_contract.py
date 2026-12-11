"""The closed W4 numeric and identifier contract is shared by both formats."""
import csv
from io import BytesIO, StringIO

import pytest
from openpyxl import Workbook

from app.ingestion.column_detector import detect_columns
from app.ingestion.normalizer import classify_import_row
from app.services.upload_file_utils import load_dataframe_from_upload


def source_file(extension, **values):
    row = dict(ticker='SYNTH', quantity='3', average_cost='100', current_price='110', **{})
    row.update(values)
    out = StringIO(newline='') if extension == 'csv' else BytesIO()
    if extension == 'csv':
        writer = csv.writer(out)
        writer.writerow(row)
        writer.writerow(row.values())
        return out.getvalue().encode()
    book = Workbook()
    book.active.append(list(row))
    book.active.append(list(row.values()))
    book.save(out)
    book.close()
    return out.getvalue()


def classify(extension, **values):
    frame = load_dataframe_from_upload(f'synthetic.{extension}', source_file(extension, **values))
    return classify_import_row(frame.iloc[0], detect_columns(list(frame.columns)).mapping)


@pytest.mark.parametrize('extension', ['csv', 'xlsx'])
@pytest.mark.parametrize('field,value', [
    ('quantity', '1000000000001'), ('quantity', '0.0000001'),
    ('average_cost', '1000000001'), ('average_cost', '0.00001'),
    ('current_price', '1000000001'), ('current_price', '0.00001'),
])
def test_import_numeric_bounds_reject_without_rounding(extension, field, value):
    result = classify(extension, **{field: value})
    assert result.holding is None
    assert f'invalid {field}' in result.errors


@pytest.mark.parametrize('extension', ['csv', 'xlsx'])
def test_numeric_boundaries_and_trailing_zeroes_preserve_values(extension):
    result = classify(extension, quantity='1000000000000.000000', average_cost='1000000000.0000', current_price='0.0001000')
    assert not result.errors
    assert result.holding.quantity == 1e12
    assert result.holding.average_cost == 1e9
    assert result.holding.current_price == .0001
    fractional = classify(extension, quantity='0.000001', average_cost='0.0001')
    assert not fractional.errors


@pytest.mark.parametrize('extension', ['csv', 'xlsx'])
@pytest.mark.parametrize('ticker,exchange,expected', [
    ('nse:tcs', '', 'TCS'), ('tcs.NS', 'NSE', 'TCS'), ('bse:500209', '', '500209.BO'),
    ('500209', 'BSE', '500209.BO'), ('500209.BO', 'BSE', '500209.BO'),
    ('M&M', '', 'M&M'), ('BAJAJ-AUTO', '', 'BAJAJ-AUTO'),
    ('INE009A01021', '', 'INE009A01021'),
])
def test_identifiers_preserve_explicit_exchange(extension, ticker, exchange, expected):
    result = classify(extension, ticker=ticker, Exchange=exchange)
    assert not result.errors
    assert result.holding.ticker == expected


@pytest.mark.parametrize('extension', ['csv', 'xlsx'])
@pytest.mark.parametrize('ticker,exchange', [
    ('NASDAQ:AAPL', ''), ('AAPL.US', ''), ('NSE/BSE:TCS', ''), ('TCS IN', ''),
    ('TCS\tX', ''), ('TCS\x7fX', ''), ('ТСS', ''), ('TCS', 'NFO'),
    ('NSE:TCS', 'BSE'), ('500209.BO', 'NSE'), ('BSE:TCS.NS', ''),
    ('INE009A01022', ''), ('US0378331005', ''), ('INE009A0102X', ''),
])
def test_unsupported_ambiguous_or_invalid_identifiers_are_row_errors(extension, ticker, exchange):
    result = classify(extension, ticker=ticker, Exchange=exchange)
    assert result.holding is None
    assert any('ticker' in error or 'exchange' in error or 'ISIN' in error for error in result.errors)


def test_exchange_declaration_cannot_be_hidden_by_custom_mapping():
    import pandas as pd
    result = classify_import_row(pd.Series({'ticker': 'SYNTH', 'quantity': '3', 'average_cost': '100', 'Exchange': 'NYSE'}),
                                 {'ticker': 'ticker', 'quantity': 'quantity', 'average_cost': 'average_cost'})
    assert result.holding is None


def test_bse_header_is_an_explicit_exchange_declaration():
    # A custom mapping to the BSE-labelled source must retain that exchange.
    import pandas as pd
    result = classify_import_row(pd.Series({'BSE Code': '500209', 'quantity': '3', 'average_cost': '100'}),
                                 {'ticker': 'BSE Code', 'quantity': 'quantity', 'average_cost': 'average_cost'})
    assert result.holding.ticker == '500209.BO'


@pytest.mark.parametrize('extension', ['csv', 'xlsx'])
@pytest.mark.parametrize('declaration,value', [
    ('Quantity Unit', 'lots'), ('Price Unit', 'paise'), ('Fund Category', 'Bond'),
    ('Instrument Class', 'Crypto'), ('Price.Currency (reported)', 'USD'),
    ('Trading.Exchange [reported]', 'NFO'), ('Quantity.Unit (reported)', 'lots'),
])
def test_declared_unsupported_units_classes_and_decorations_cannot_be_hidden(extension, declaration, value):
    result = classify(extension, **{declaration: value})
    assert result.holding is None and result.errors


@pytest.mark.parametrize('field,header', [
    ('quantity', 'Lots'), ('quantity', 'Quantity (%)'),
    ('average_cost', 'Average Cost (paise)'), ('current_price', 'Current Price (INR/lot)'),
])
def test_custom_mapping_cannot_silently_change_financial_units(field, header):
    import pandas as pd
    row = {'ticker': 'SYNTH', 'quantity': '3', 'average_cost': '100', header: '100'}
    mapping = {'ticker': 'ticker', 'quantity': 'quantity', 'average_cost': 'average_cost', field: header}
    assert classify_import_row(pd.Series(row), mapping).holding is None


def test_declaration_columns_cannot_be_fuzzy_mapped_as_financial_values():
    result = detect_columns(['Stock Exchange', 'Quantity Unit', 'Price Unit', 'Asset Class'])
    assert result.mapping['ticker'] is None
    assert result.mapping['quantity'] is None
    assert result.mapping['current_price'] is None


def test_committed_golden_fixtures_match_expected_financial_values():
    import json
    from pathlib import Path
    root = Path(__file__).parent / 'fixtures/w4'
    expected = json.loads((root / 'golden.expected.json').read_text())
    canonical = []
    for extension in ['csv', 'xlsx']:
        frame = load_dataframe_from_upload(f'golden.{extension}', (root / f'golden.{extension}').read_bytes())
        mapping = detect_columns(list(frame.columns)).mapping
        holdings = []
        for index, wanted in enumerate(expected):
            result = classify_import_row(frame.iloc[index], mapping)
            assert not result.errors
            payload = result.holding.model_dump(mode='json')
            assert all(payload[key] == value for key, value in wanted.items())
            assert all(result.canonical[key] == value for key, value in wanted.items())
            holdings.append(payload)
        canonical.append(holdings)
    assert canonical[0] == canonical[1]


@pytest.mark.parametrize('header', ['Average Cost USD', 'USD_Average_Cost', 'AvgCostUSD', 'Average Cost XPF', 'Current Price EUR INR'])
def test_unbracketed_foreign_or_unknown_price_qualifiers_cannot_become_inr(header):
    import pandas as pd
    result = classify_import_row(pd.Series({'ticker': 'SYNTH', 'quantity': '3', header: '100'}),
        {'ticker': 'ticker', 'quantity': 'quantity', 'average_cost': header})
    assert result.holding is None and 'currency' in '; '.join(result.errors)
