"""
Portfolio Service — Business Logic Layer
------------------------------------------
Coordinates between data providers, repositories, and analytics.
Routes call services. Services call repositories and providers.
Business rules live here, not in routes or repositories.
"""

from datetime import datetime, timezone
from sqlalchemy.orm import Session
from typing import Any, Optional, Sequence
import pandas as pd
from app.core.public_errors import FailureReason, public_reason

from app.repositories.portfolio_repository import PortfolioRepository
from app.data_providers.base import BaseDataProvider
from app.models.portfolio import Holding as HoldingORM, Portfolio as PortfolioORM
from app.schemas.portfolio import (
    HoldingCreate,
    PortfolioSummary,
    SectorAllocation,
    RiskSnapshot,
    TopHoldingWeight,
    FundamentalsSummary,
    PortfolioBundleMeta,
)
from app.market_data.read import observation_for, usable


class PortfolioReadService:
    """
    R1 uses read_bundle for a locked accepted-position decimal ledger.

    Identity/projection helpers and static calculations remain compatibility
    boundaries for deferred analytics; they are not the R1 bundle methodology.
    """

    def __init__(self, db: Session, user_id: Optional[int] = None):
        self.db = db
        # Tenancy scope. None → legacy single-user (global) behavior, used when
        # AUTH_ENABLED is off. An int → all reads are restricted to that user's
        # portfolios, so no user can see another user's data.
        self.user_id = user_id
        self.repo = PortfolioRepository(db, user_id=user_id)

    def read_bundle(self, *, portfolio_id=None, revision_id=None, expected_read_token=None, now=None):
        from app.services.portfolio_read_model import read_current_bundle
        from sqlalchemy.exc import OperationalError
        from app.core.errors import PublicServiceError
        try:
            return read_current_bundle(
                self.db, user_id=self.user_id, portfolio_id=portfolio_id,
                revision_id=revision_id, expected_read_token=expected_read_token, now=now,
            )
        except OperationalError as error:
            if getattr(error.orig, 'pgcode', None) in ('55P03', '57014'):
                raise PublicServiceError(503, 'Portfolio is busy. Retry the read.', headers={'Retry-After': '1'}) from None
            raise

    # ── Portfolio identity and holdings reads ────────────────────────────────

    def _scope(self, query):
        """Restrict a Portfolio query to the current tenant when scoped."""
        if self.user_id is not None:
            return query.filter(PortfolioORM.user_id == self.user_id)
        return query

    def get_active_portfolio(self) -> Optional[PortfolioORM]:
        return (
            self._scope(self.db.query(PortfolioORM))
            .filter(PortfolioORM.is_active == True)  # noqa: E712
            .first()
        )

    def get_default_portfolio(self) -> Optional[PortfolioORM]:
        active = self.get_active_portfolio()
        if active:
            return active
        return (
            self._scope(self.db.query(PortfolioORM))
            .order_by(PortfolioORM.updated_at.desc())
            .first()
        )

    def get_portfolio(self, portfolio_id: int) -> Optional[PortfolioORM]:
        return (
            self._scope(self.db.query(PortfolioORM))
            .filter(PortfolioORM.id == portfolio_id)
            .first()
        )

    def get_active_portfolio_identity(self) -> tuple[Optional[int], Optional[str]]:
        active = (
            self._scope(self.db.query(PortfolioORM))
            .filter(PortfolioORM.is_active == True)  # noqa: E712
            .with_entities(PortfolioORM.id, PortfolioORM.name)
            .first()
        )
        if active:
            return active.id, active.name
        return None, None

    def get_active_holdings(self) -> list[HoldingORM]:
        active = self.get_active_portfolio()
        if active is None:
            return []
        return self.get_portfolio_holdings(active.id)

    def get_portfolio_holdings(self, portfolio_id: int) -> list[HoldingORM]:
        portfolio = (
            self._scope(self.db.query(PortfolioORM))
            .filter(PortfolioORM.id == portfolio_id)
            .with_for_update(read=True)
            .populate_existing()
            .first()
        )
        if portfolio is None:
            return []
        holdings = (
            self.db.query(HoldingORM)
            .filter(HoldingORM.portfolio_id == portfolio_id)
            .all()
        )
        from app.services.revision_service import verify_active_projection

        verify_active_projection(self.db, portfolio, holdings)
        from app.market_data.storage import current_observations, price_for
        grouped={}
        for observation in current_observations(self.db,portfolio,kind='price'):
            grouped.setdefault(observation.ticker,[]).append(observation)
        now=datetime.now(timezone.utc)
        for holding in holdings:
            holding.price_observation=price_for(self.db,portfolio,holding,now=now,observations=grouped.get(holding.ticker,[]))
        return holdings

    # ── Canonical portfolio calculations ─────────────────────────────────────

    @staticmethod
    def compute_holding_metrics(holdings: Sequence[Any]) -> list[dict]:
        valuation_rows = []
        total_value = 0.0
        for h in holdings:
            observation=observation_for(h)
            valuation_price=observation.value if usable(observation,h) else None
            market_val=h.quantity*valuation_price if valuation_price is not None else None
            valuation_rows.append((h, observation, valuation_price, observation.quality, market_val))
            total_value += market_val if market_val is not None else 0

        enriched: list[dict] = []

        complete=all(row[-1] is not None for row in valuation_rows)
        for h, observation, valuation_price, canonical_status, market_val in valuation_rows:
            market_value_uses_fallback=False
            trusted_current_price=valuation_price is not None
            pnl = (
                (valuation_price - h.average_cost) * h.quantity
                if trusted_current_price
                else None
            )
            pnl_pct = (
                (valuation_price - h.average_cost) / h.average_cost * 100
                if trusted_current_price and h.average_cost > 0
                else None
            )
            weight = (market_val / total_value * 100) if complete and total_value > 0 else None

            if hasattr(h, "model_dump"):
                h_dict = h.model_dump()
            else:
                h_dict = {
                    "id": getattr(h, "id", None),
                    "ticker": h.ticker,
                    "name": h.name,
                    "quantity": h.quantity,
                    "average_cost": h.average_cost,
                    "current_price": h.current_price,
                    "sector": h.sector,
                    "asset_class": getattr(h, "asset_class", None) or "Equity",
                    "currency": getattr(h, "currency", None),
                    "industry": getattr(h, "industry", None),
                    "purchase_date": getattr(h, "purchase_date", None),
                    "notes": getattr(h, "notes", None),
                    "data_source": getattr(h, "data_source", None),
                    "price_status": getattr(h, "price_status", None),
                    "price_source": getattr(h, "price_source", None),
                    "price_timestamp": getattr(h, "price_timestamp", None),
                    "price_failure_reason": getattr(h, "price_failure_reason", None),
                    "sector_status": getattr(h, "sector_status", None),
                    "fundamentals_status": getattr(h, "fundamentals_status", None),
                    "enrichment_status": getattr(h, "enrichment_status", None),
                }

            h_dict['price_observation']=observation.model_dump(mode='json')
            h_dict['current_price']=observation.value
            h_dict['price_source']=observation.source
            h_dict['price_timestamp']=observation.as_of
            h_dict["price_status"] = canonical_status
            h_dict["price_failure_reason"] = public_reason(
                h_dict.get("price_failure_reason"), FailureReason.PRICE_FAILED
            )
            if market_value_uses_fallback and not h_dict.get("price_source"):
                h_dict["price_source"] = "average_cost"

            h_dict["market_value"] = round(market_val, 2) if market_val is not None else None
            h_dict["pnl"]          = round(pnl, 2) if pnl is not None else None
            h_dict["pnl_pct"]      = round(pnl_pct, 4) if pnl_pct is not None else None
            h_dict["weight"]       = round(weight, 4) if weight is not None else None
            h_dict["market_value_uses_fallback"] = market_value_uses_fallback
            enriched.append(h_dict)

        return enriched

    @staticmethod
    def compute_summary_from_enriched(
        enriched: list[dict],
        data_source: str,
    ) -> PortfolioSummary:
        if not enriched:
            return PortfolioSummary(
                total_value=0,
                total_cost=0,
                total_pnl=0,
                total_pnl_pct=0,
                num_holdings=0,
                data_source=data_source,
            )

        total_value = sum(float(h.get("market_value") or 0) for h in enriched)
        currency_invalid=sum(h.get('currency')!='INR' for h in enriched)
        priced=sum(h.get('market_value') is not None for h in enriched)
        complete=priced==len(enriched) and not currency_invalid
        total_cost = sum(
            float(h.get("quantity") or 0) * float(h.get("average_cost") or 0)
            for h in enriched if h.get('currency')=='INR'
        )
        total_pnl = total_value - total_cost
        total_pnl_pct = (total_pnl / total_cost * 100) if total_cost > 0 else 0.0
        sector_values: dict[str, float] = {}
        for h in enriched:
            sector = h.get("sector") or "Unknown"
            sector_values[sector] = sector_values.get(sector, 0.0) + float(h.get("market_value") or 0)
        top_sector = max(sector_values, key=sector_values.get) if sector_values else None

        return PortfolioSummary(
            total_value=round(total_value,2) if priced else None,
            total_cost=round(total_cost,2) if not currency_invalid else None,
            total_pnl=round(total_pnl,2) if complete else None,
            total_pnl_pct=round(total_pnl_pct,2) if complete else None,
            valuation_complete=complete, priced_holdings=priced, missing_holdings=len(enriched)-priced,
            coverage_pct=round(100*priced/len(enriched),2), unsupported_currency_holdings=currency_invalid,
            num_holdings=len(enriched),
            top_sector=top_sector,
            data_source=data_source,
        )

    @staticmethod
    def compute_sector_allocation_from_enriched(enriched: list[dict]) -> list[SectorAllocation]:
        sector_data: dict[str, dict] = {}
        total_value = sum(float(h.get("market_value") or 0) for h in enriched)

        for h in enriched:
            if h.get('market_value') is None:
                continue
            sector = h.get("sector") or "Unknown"
            if sector not in sector_data:
                sector_data[sector] = {"value": 0.0, "count": 0}
            sector_data[sector]["value"] += float(h.get("market_value") or 0)
            sector_data[sector]["count"] += 1

        return [
            SectorAllocation(
                sector=sector,
                value=round(data["value"], 2),
                weight_pct=round(data["value"] / total_value * 100, 2) if total_value else 0,
                num_holdings=data["count"],
            )
            for sector, data in sorted(
                sector_data.items(), key=lambda x: x[1]["value"], reverse=True
            )
        ]

    # ── Risk snapshot computation ──────────────────────────────────────────────

    @staticmethod
    def compute_risk_snapshot(
        enriched: list[dict],
        sectors:  list[SectorAllocation],
    ) -> Optional[RiskSnapshot]:
        """
        Compute concentration + diversification metrics from pre-enriched holdings.

        Ports computeRiskSnapshot() from frontend/src/lib/risk.ts to Python so
        the metric is authoritative and consistent across every consumer (dashboard,
        risk page, advisor context, API clients).

        Formulas match the TypeScript implementation exactly — HHI, effective_n,
        diversification score, and risk profile classification all use the same
        thresholds and weighting scheme.
        """
        if not enriched or any(h.get('weight') is None for h in enriched):
            return None

        num_holdings = len(enriched)
        num_sectors  = len(sectors)

        # ── Sort helpers ───────────────────────────────────────────────────────
        by_weight = sorted(enriched, key=lambda h: h.get("weight", 0.0), reverse=True)
        by_sector = sorted(sectors,  key=lambda s: s.weight_pct, reverse=True)

        # ── Concentration metrics ──────────────────────────────────────────────
        max_holding_weight = by_weight[0].get("weight", 0.0) if by_weight else 0.0
        top3_weight = sum(h.get("weight", 0.0) for h in by_weight[:3])
        top5_weight = sum(h.get("weight", 0.0) for h in by_weight[:5])

        max_sector_weight = by_sector[0].weight_pct if by_sector else 0.0
        max_sector_name   = by_sector[0].sector     if by_sector else "Unknown"

        # ── HHI — Σ(weight_i / 100)² ──────────────────────────────────────────
        hhi_raw = sum((h.get("weight", 0.0) / 100) ** 2 for h in enriched)
        hhi     = min(1.0, max(0.0, hhi_raw))  # clamp for floating-point edge cases

        # Effective N = 1/HHI (equivalent equal-weight positions)
        effective_n = (1.0 / hhi) if hhi > 0 else float(num_holdings)

        # ── Diversification score (0–100) ──────────────────────────────────────
        # Component A: weight balance (70 pts)
        hhi_ideal = 1.0 / num_holdings if num_holdings > 1 else 1.0
        hhi_range = 1.0 - hhi_ideal
        if num_holdings > 1 and hhi_range > 0:
            hhi_component = max(0.0, (1.0 - hhi) / hhi_range) * 70.0
        else:
            hhi_component = 0.0

        # Component B: sector breadth (30 pts — full credit at ≥5 sectors)
        sector_component = min(30.0, max(0.0, (num_sectors - 1) * 7.5))

        diversification_score = round(min(100.0, max(0.0, hhi_component + sector_component)))

        # ── Risk profile (priority order — mirrors TypeScript exactly) ─────────
        top_ticker = (
            by_weight[0].get("ticker", "Top holding")
            .upper()
            .rstrip(".NS").rstrip(".BSE").rstrip(".BO")
            if by_weight else "Top holding"
        )

        if max_holding_weight >= 40 or hhi >= 0.30:
            risk_profile = "highly_concentrated"
            risk_reason  = (
                f"{top_ticker} alone represents {max_holding_weight:.1f}% of the portfolio. "
                "Single-stock concentration is very high — a sharp move in this stock "
                "heavily impacts overall returns."
            )
        elif max_sector_weight >= 60:
            risk_profile = "sector_concentrated"
            risk_reason  = (
                f"{max_sector_name} makes up {max_sector_weight:.1f}% of the portfolio. "
                "This heavy sector tilt means the portfolio is exposed to industry-wide "
                "headwinds or regulatory changes."
            )
        elif top3_weight >= 60 or num_sectors <= 2:
            risk_profile = "aggressive"
            risk_reason  = (
                f"Top 3 holdings account for {top3_weight:.1f}% of the portfolio across "
                f"only {num_sectors} sector{'s' if num_sectors != 1 else ''}. "
                "Limited diversification amplifies both upside and downside."
            )
        elif num_sectors >= 5 and hhi <= 0.12:
            risk_profile = "conservative"
            risk_reason  = (
                f"Portfolio is spread across {num_sectors} sectors with balanced position "
                f"sizes (HHI = {hhi:.3f}). This is a well-diversified, lower-concentration profile."
            )
        else:
            risk_profile = "moderate"
            risk_reason  = (
                f"Portfolio shows reasonable diversification across {num_sectors} "
                f"sector{'s' if num_sectors != 1 else ''} with no single position dominating. "
                "Some concentration exists but within normal bounds."
            )

        # ── Flags ──────────────────────────────────────────────────────────────
        single_stock_flag         = max_holding_weight >= 30.0
        sector_concentration_flag = max_sector_weight  >= 50.0

        # ── Top holdings for ConcentrationBreakdown chart ──────────────────────
        top_holdings_by_weight = [
            TopHoldingWeight(
                ticker=h.get("ticker", ""),
                name=h.get("name", "") or "",
                weight=h.get("weight", 0.0),
                sector=h.get("sector") or "Unknown",
            )
            for h in by_weight[:8]
        ]

        return RiskSnapshot(
            max_holding_weight=round(max_holding_weight, 4),
            top3_weight=round(top3_weight, 4),
            top5_weight=round(top5_weight, 4),
            max_sector_weight=round(max_sector_weight, 4),
            max_sector_name=max_sector_name,
            num_holdings=num_holdings,
            num_sectors=num_sectors,
            hhi=round(hhi, 6),
            effective_n=round(effective_n, 2),
            diversification_score=diversification_score,
            risk_profile=risk_profile,
            risk_profile_reason=risk_reason,
            single_stock_flag=single_stock_flag,
            sector_concentration_flag=sector_concentration_flag,
            top_holdings_by_weight=top_holdings_by_weight,
        )


class PortfolioService:

    def __init__(self, db: Session, provider: BaseDataProvider, user_id: Optional[int] = None,
                 *, portfolio_id=None, revision_id=None, expected_read_token=None):
        self.db = db
        self.provider = provider
        provider_owner = getattr(provider, '_user_id', None)
        if user_id is not None and provider_owner is not None and user_id != provider_owner:
            raise ValueError('Portfolio provider owner does not match read owner')
        self.user_id = user_id if user_id is not None else provider_owner
        self.reader = PortfolioReadService(db, user_id=self.user_id)
        self.repo = self.reader.repo
        self.read_options = dict(portfolio_id=portfolio_id if portfolio_id is not None else getattr(provider, '_portfolio_id', None), revision_id=revision_id, expected_read_token=expected_read_token)
        if provider.mode_name != 'uploaded' and any(v is not None for v in self.read_options.values()):
            from app.core.errors import PublicServiceError
            raise PublicServiceError(422, 'Revision-scoped reads require uploaded mode.')

    def _read_core(self):
        return self.reader.read_bundle(**self.read_options)

    async def get_holdings(self) -> list[dict]:
        """Fetch holdings from the active data provider."""
        if self.provider.mode_name == 'uploaded':
            return [h.model_dump() for h in self._read_core().holdings]
        holdings = await self.provider.get_holdings()
        return self.reader.compute_holding_metrics(holdings)

    async def get_summary(self) -> PortfolioSummary:
        """Compute portfolio-level KPIs."""
        if self.provider.mode_name == 'uploaded':
            return self._read_core().summary
        holdings = await self.provider.get_holdings()
        enriched = self.reader.compute_holding_metrics(holdings)
        return self.reader.compute_summary_from_enriched(enriched, self.provider.mode_name)

    async def get_sector_allocation(self) -> list[SectorAllocation]:
        """Compute sector-level breakdown for pie/donut charts."""
        if self.provider.mode_name == 'uploaded':
            return self._read_core().sectors
        holdings = await self.provider.get_holdings()
        enriched = self.reader.compute_holding_metrics(holdings)
        return self.reader.compute_sector_allocation_from_enriched(enriched)

    # ── Fundamentals summary (DB count only — no live API calls) ──────────────

    def _compute_fundamentals_summary(self, portfolio_id: Optional[int]) -> FundamentalsSummary:
        """
        Return lightweight fundamentals availability metadata.

        Counts holdings with fundamentals_status = 'fetched' from the DB.
        Never calls yfinance or any external API — fast indexed query only.
        Full weighted metrics are served by GET /analytics/ratios.
        """
        if portfolio_id is None:
            return FundamentalsSummary()

        try:
            from app.models.portfolio import Holding as HoldingORM
            holdings = (
                self.db.query(HoldingORM)
                .filter(HoldingORM.portfolio_id == portfolio_id)
                .with_entities(HoldingORM.fundamentals_status)
                .all()
            )
            total = len(holdings)
            if total == 0:
                return FundamentalsSummary()

            with_data = sum(
                1 for row in holdings
                if row.fundamentals_status == "fetched"
            )
            coverage_pct = round(with_data / total * 100, 1) if total > 0 else None
            return FundamentalsSummary(
                available=with_data > 0,
                total_holdings=total,
                holdings_with_data=with_data,
                coverage_pct=coverage_pct,
            )
        except Exception:
            return FundamentalsSummary()

    # ── Bundle meta ────────────────────────────────────────────────────────────

    def _get_bundle_meta(
        self,
        enriched:      list[dict],
        portfolio_id:  Optional[int],
        portfolio_name: Optional[str],
    ) -> PortfolioBundleMeta:
        """
        Build provenance metadata for the portfolio bundle response.
        Includes mode, portfolio identity, timestamp, and data quality flags.
        """
        as_of = datetime.now(tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

        price_coverage: dict[str, int] = {}
        for h in enriched:
            status = h.get("price_status") or "unknown"
            price_coverage[status] = price_coverage.get(status, 0) + 1

        partial_data = any(h.get('market_value') is None for h in enriched)

        # Enrichment complete — check whether any holdings are still pending
        enrichment_complete = True
        if portfolio_id is not None:
            try:
                from app.models.portfolio import Holding as HoldingORM
                pending_count = (
                    self.db.query(HoldingORM)
                    .filter(
                        HoldingORM.portfolio_id == portfolio_id,
                        HoldingORM.enrichment_status == "pending",
                    )
                    .count()
                )
                enrichment_complete = pending_count == 0
            except Exception:
                enrichment_complete = True  # safe default

        # Derive cross-module aligned fields
        # incomplete — mirrors /analytics/ratios, /quant/full, /peers/{ticker}
        incomplete = not enrichment_complete or partial_data

        # lifecycle_state — single discriminated label consumed directly by the frontend
        if not enriched:
            lifecycle_state = "empty"
        elif not enrichment_complete:
            lifecycle_state = "enriching"
        elif partial_data:
            lifecycle_state = "degraded"
        else:
            lifecycle_state = "ready"

        return PortfolioBundleMeta(
            mode=self.provider.mode_name,
            portfolio_id=portfolio_id,
            portfolio_name=portfolio_name,
            data_classification=self._resolve_data_classification(portfolio_id),
            as_of=as_of,
            enrichment_complete=enrichment_complete,
            partial_data=partial_data,
            price_coverage=price_coverage,
            incomplete=incomplete,
            lifecycle_state=lifecycle_state,
        )

    # ── Active portfolio resolution ────────────────────────────────────────────

    def _resolve_active_portfolio(self) -> tuple[Optional[int], Optional[str]]:
        """
        Return (portfolio_id, portfolio_name) for the currently active portfolio.
        Returns (None, None) if no active portfolio exists in the DB.
        This gives the meta field a definitive portfolio identity.
        """
        try:
            return self.reader.get_active_portfolio_identity()
        except Exception:
            return None, None

    def _resolve_data_classification(self, portfolio_id: Optional[int]) -> str:
        if portfolio_id is None:
            return "unknown"
        portfolio = self.reader.get_portfolio(portfolio_id)
        return portfolio.data_classification if portfolio is not None else "unknown"

    # ── Main bundle endpoint ───────────────────────────────────────────────────

    async def get_full(self) -> dict:
        """
        Canonical portfolio intelligence bundle: one provider call, one response.

        Returns holdings (with pre-computed metrics), summary, sector allocation,
        risk snapshot, fundamentals availability summary, and provenance metadata.

        Makes exactly ONE call to the data provider, then computes everything
        from that result set.  Replaces three separate /portfolio/* endpoint calls.

        Risk snapshot is computed server-side here — eliminates the duplicated
        client-side computeRiskSnapshot() calls in dashboard and risk pages.
        """
        if self.provider.mode_name == 'uploaded':
            bundle = self._read_core()
            return dict(holdings=[h.model_dump() for h in bundle.holdings], summary=bundle.summary,
                        sectors=bundle.sectors, risk_snapshot=None, fundamentals_summary=bundle.fundamentals_summary,
                        meta=bundle.meta, consistency=bundle.consistency)
        holdings = await self.provider.get_holdings()
        portfolio_id, portfolio_name = self._resolve_active_portfolio()

        if not holdings:
            return {
                "holdings": [],
                "summary": PortfolioSummary(
                    total_value=0,
                    total_cost=0,
                    total_pnl=0,
                    total_pnl_pct=0,
                    num_holdings=0,
                    data_source=self.provider.mode_name,
                ),
                "sectors":              [],
                "risk_snapshot":        None,
                "fundamentals_summary": FundamentalsSummary(),
                "meta": PortfolioBundleMeta(
                    mode=self.provider.mode_name,
                    portfolio_id=portfolio_id,
                    portfolio_name=portfolio_name,
                    data_classification=self._resolve_data_classification(portfolio_id),
                    as_of=datetime.now(tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                    enrichment_complete=True,
                    partial_data=False,
                    incomplete=False,
                    lifecycle_state="empty",
                ),
            }

        enriched = self.reader.compute_holding_metrics(holdings)
        summary = self.reader.compute_summary_from_enriched(enriched, self.provider.mode_name)
        sectors = self.reader.compute_sector_allocation_from_enriched(enriched)

        # ── Risk snapshot ──────────────────────────────────────────────────────
        risk_snapshot = self.reader.compute_risk_snapshot(enriched, sectors) if summary.valuation_complete else None

        # ── Fundamentals summary (fast DB count, no API call) ──────────────────
        fundamentals_summary = self._compute_fundamentals_summary(portfolio_id)

        # ── Bundle meta ────────────────────────────────────────────────────────
        meta = self._get_bundle_meta(enriched, portfolio_id, portfolio_name)

        return {
            "holdings":             enriched,
            "summary":              summary,
            "sectors":              sectors,
            "risk_snapshot":        risk_snapshot,
            "fundamentals_summary": fundamentals_summary,
            "meta":                 meta,
        }

    async def process_uploaded_file(self, file_path: str) -> list[HoldingCreate]:
        """
        Parse an uploaded Excel or CSV portfolio file into HoldingCreate objects.
        Expected columns: ticker, name, quantity, average_cost, sector (optional)
        """
        if file_path.endswith(".csv"):
            df = pd.read_csv(file_path)
        else:
            df = pd.read_excel(file_path)

        # Normalise column names
        df.columns = df.columns.str.lower().str.strip().str.replace(" ", "_")

        required_cols = {"ticker", "name", "quantity", "average_cost"}
        missing = required_cols - set(df.columns)
        if missing:
            raise ValueError(
                f"Uploaded file is missing required columns: {missing}. "
                f"Found columns: {list(df.columns)}"
            )

        holdings = []
        for _, row in df.iterrows():
            holdings.append(
                HoldingCreate(
                    ticker=str(row["ticker"]).strip().upper(),
                    name=str(row["name"]).strip(),
                    quantity=float(row["quantity"]),
                    average_cost=float(row["average_cost"]),
                    current_price=float(row.get("current_price", row["average_cost"])),
                    sector=str(row.get("sector", "Unknown")).strip(),
                )
            )

        return holdings
