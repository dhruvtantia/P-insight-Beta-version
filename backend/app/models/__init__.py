# Register all ORM models so SQLAlchemy sees them before create_all
from app.models import user             # noqa: F401  ← tenancy owner
from app.models import account_lifecycle  # noqa: F401
from app.models import revision         # noqa: F401
from app.models import source_blob      # noqa: F401
from app.models import import_command   # noqa: F401
from app.models import jobs             # noqa: F401
from app.models import portfolio        # noqa: F401
from app.models import snapshot         # noqa: F401
from app.models import broker_connection  # noqa: F401
from app.models import history          # noqa: F401  ← portfolio_history + benchmark_history
from app.models import market_observation  # noqa: F401
