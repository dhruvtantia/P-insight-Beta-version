"""Source metadata must fit PostgreSQL without losing the original filename."""
import pytest

from app.db.database import SessionLocal
from app.models.portfolio import Portfolio
from app.services.portfolio_manager import PortfolioManagerService
from app.services.upload_file_utils import load_dataframe_from_upload, UploadServiceError
from tests.test_revision_service import setup_portfolios, holding

CSV = b'ticker,quantity,average_cost\nSYNTH,3,100\n'


@pytest.mark.parametrize('filename', ['x' * 252 + '.csv', 'bad\x00.csv', 'folder/source.csv', 'bad\\source.csv', 'bad\n.csv'])
def test_invalid_filename_metadata_is_rejected_before_dataframe_parse(filename):
    with pytest.raises(UploadServiceError) as error:
        load_dataframe_from_upload(filename, CSV)
    assert error.value.status_code == 422
    assert filename not in error.value.detail


def test_full_filename_is_preserved_but_generated_portfolio_name_fits_storage():
    owner, _, _, _ = setup_portfolios()
    filename = 'x' * 251 + '.csv'
    with SessionLocal() as db:
        portfolio = PortfolioManagerService(db, user_id=owner).save_uploaded_portfolio(
            [holding('SYNTH')], filename, source_content=CSV,
        )
        assert portfolio.upload_filename == filename
        assert len(portfolio.name) == 100
        assert portfolio.name.startswith('Upload — ')
        assert portfolio.name.endswith('…')


def test_invalid_explicit_upload_name_does_not_deactivate_previous_portfolio():
    owner, _, portfolio_id, _ = setup_portfolios()
    with SessionLocal.begin() as db:
        db.get(Portfolio, portfolio_id).is_active = True
    with SessionLocal() as db:
        with pytest.raises(ValueError):
            PortfolioManagerService(db, user_id=owner).save_uploaded_portfolio(
                [holding('SYNTH')], 'source.csv', name='x' * 101, source_content=CSV,
            )
        assert db.get(Portfolio, portfolio_id).is_active is True


@pytest.mark.parametrize('path', [
    '/api/v1/upload/parse', '/api/v1/upload/confirm', '/api/v1/upload/v2/confirm',
    '/api/v1/portfolio/upload', '/api/v1/portfolios/999999/refresh',
])
def test_all_routes_reject_oversized_filename_without_writes(client, path):
    from app.models.portfolio import Holding
    with SessionLocal() as db:
        before = db.query(Portfolio).count(), db.query(Holding).count()
    response = client.post(path, files={'file': ('x' * 252 + '.csv', CSV)}, data={
        'column_mapping': '{"ticker":"ticker","quantity":"quantity","average_cost":"average_cost"}',
    })
    assert response.status_code == 422
    assert response.json()['detail'] == 'Invalid upload filename metadata.'
    with SessionLocal() as db:
        assert (db.query(Portfolio).count(), db.query(Holding).count()) == before
