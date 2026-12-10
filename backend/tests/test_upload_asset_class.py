"""Declared asset classes must not be silently changed into Equity or sector."""
import csv
from io import BytesIO, StringIO

import pytest
from openpyxl import Workbook

from app.ingestion.column_detector import detect_columns
from app.ingestion.normalizer import preview_rows, normalize_to_holdings
from app.services.upload_file_utils import load_dataframe_from_upload
from app.services.upload_v2_service import classify_rows_v2


def asset_file(extension, value, header='Asset Class'):
    columns = ['ticker', 'quantity', 'average_cost', header]
    row = ['SYNTH', '3', '100', value]
    if extension == 'csv':
        output = StringIO(newline='')
        writer = csv.writer(output)
        writer.writerow(columns)
        writer.writerow(row)
        return output.getvalue().encode()
    book = Workbook()
    book.active.append(columns)
    book.active.append(row)
    output = BytesIO()
    book.save(output)
    book.close()
    return output.getvalue()


@pytest.mark.parametrize('header', ['Asset Class', 'asset_type', 'Security Type', 'Instrument Type'])
@pytest.mark.parametrize('value,expected', [('ETF', 'ETF'), ('equities', 'Equity'), ('Exchange-Traded Fund', 'ETF'), ('', 'Equity')])
def test_explicit_class_has_csv_xlsx_preview_confirm_parity(header, value, expected):
    results = []
    for extension in ['csv', 'xlsx']:
        frame = load_dataframe_from_upload(f'source.{extension}', asset_file(extension, value, header))
        mapping = detect_columns(list(frame.columns)).mapping
        assert mapping.get('asset_class') == header
        assert mapping.get('sector') is None
        preview = preview_rows(frame, mapping)
        legacy, skipped = normalize_to_holdings(frame, mapping)
        v2, rejected, _ = classify_rows_v2(frame, mapping)
        assert not skipped and not rejected
        assert legacy[0].asset_class == v2[0].asset_class == expected
        assert preview[0]['asset_class'] == expected
        assert legacy[0].sector is None
        results.append(v2[0].model_dump(mode='json'))
    assert results[0] == results[1]


@pytest.mark.parametrize('extension', ['csv', 'xlsx'])
@pytest.mark.parametrize('value', ['Bond', 'Mutual Fund', 'Crypto', 'unknown-private-value'])
def test_unsupported_class_cannot_be_hidden_by_omitting_mapping(extension, value):
    frame = load_dataframe_from_upload(f'source.{extension}', asset_file(extension, value))
    mapping = {'ticker': 'ticker', 'quantity': 'quantity', 'average_cost': 'average_cost'}
    preview = preview_rows(frame, mapping)
    legacy, skipped = normalize_to_holdings(frame, mapping)
    accepted, rejected, _ = classify_rows_v2(frame, mapping)
    assert legacy == accepted == []
    assert len(skipped) == len(rejected) == 1
    assert 'asset_class' in preview[0]['_error']
    assert preview[0]['asset_class'] is None
    assert value not in preview[0]['_error']


def test_conflicting_declarations_fail_closed():
    import pandas as pd
    frame = pd.DataFrame([{'ticker': 'SYNTH', 'quantity': '3', 'average_cost': '100',
                           'Asset Class': 'Equity', 'Security Type': 'ETF'}])
    mapping = detect_columns(list(frame.columns)).mapping
    assert 'conflicting asset_class' in preview_rows(frame, mapping)[0]['_error']


def test_custom_mapped_class_is_preserved():
    frame = load_dataframe_from_upload('source.csv', asset_file('csv', 'ETF', 'Custom Label'))
    mapping = {'ticker': 'ticker', 'quantity': 'quantity', 'average_cost': 'average_cost', 'asset_class': 'Custom Label'}
    holdings, skipped = normalize_to_holdings(frame, mapping)
    assert not skipped and holdings[0].asset_class == 'ETF'


def test_asset_metadata_cannot_be_auto_detected_as_ticker():
    result = detect_columns(['Asset Type', 'quantity', 'average_cost'])
    assert result.mapping['ticker'] is None
    assert result.mapping['asset_class'] == 'Asset Type'


def test_default_class_is_not_claimed_as_a_missing_provider_enrichment_field():
    from app.ingestion.normalizer import missing_optional_columns
    assert 'asset_class' not in missing_optional_columns({})


@pytest.mark.parametrize('header', ['Asset Class (NSE)', 'Security Type [declared]', 'Asset.Class', 'Asset/Type'])
def test_decorated_class_headers_are_reserved_and_cannot_bypass_validation(header):
    frame = load_dataframe_from_upload('source.csv', asset_file('csv', 'Bond', header))
    detected = detect_columns(list(frame.columns)).mapping
    assert detected['asset_class'] == header
    assert detected['sector'] is None
    omitted = {'ticker': 'ticker', 'quantity': 'quantity', 'average_cost': 'average_cost'}
    assert 'asset_class' in preview_rows(frame, omitted)[0]['_error']
    no_ticker = detect_columns([header, 'quantity', 'average_cost'])
    assert no_ticker.mapping['ticker'] is None
