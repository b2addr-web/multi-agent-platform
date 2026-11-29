"""Deterministic measures and statistical analysis for the BI agent."""

import sqlite3
from collections import Counter, defaultdict
from contextlib import closing
from datetime import date
from statistics import mean, median
from typing import Literal, NamedTuple, TypedDict

from .bi_data import BIError, Dataset, confirmed_sales_days, sales_complete


class Measure(NamedTuple):
    dax: str
    format: str = "#,0.00"


BASE = {
    "Sales Orders": Measure(
        "VAR Orders = DISTINCTCOUNT(Sales[OrderID]) "
        "VAR SelectedDays = COUNTROWS('Calendar') RETURN IF("
        "SelectedDays > 0 && SelectedDays = SUM('Calendar'[SalesComplete]), "
        "COALESCE(Orders, 0), Orders)",
        "#,0",
    ),
    "Total Revenue": Measure(
        "IF([Sales Orders] = 0 && NOT ISBLANK([Sales Orders]), 0, "
        "DIVIDE(SUM(Sales[Gross]) - SUM(Sales[Discount]) - SUM(Sales[Refund]), 100))"
    ),
    "Cost of Goods": Measure(
        "IF([Sales Orders] = 0 && NOT ISBLANK([Sales Orders]), 0, DIVIDE(SUM(Sales[COGS]), 100))"
    ),
    "Gross Profit": Measure("[Total Revenue] - [Cost of Goods]"),
    "Average Order Value": Measure("DIVIDE([Total Revenue], [Sales Orders])"),
    "Active Customers": Measure("DISTINCTCOUNT(Sales[CustomerID])", "#,0"),
    "Running Revenue": Measure(
        "VAR LastDay = MAX('Calendar'[Date]) RETURN "
        "CALCULATE([Total Revenue], FILTER(ALLSELECTED('Calendar'), 'Calendar'[Date] <= LastDay))"
    ),
    "Top 5 Product Revenue": Measure(
        "VAR Ranked = TOPN(5, ALLSELECTED(Product[ProductID]), [Total Revenue], DESC, "
        "Product[ProductID], ASC) RETURN SUMX(Ranked, [Total Revenue])"
    ),
    "Scenario Change": Measure("DIVIDE(SELECTEDVALUE(Scenario[ChangePct], 0), 100)", "0.0%"),
    "Scenario Revenue": Measure("[Total Revenue] * (1 + [Scenario Change])"),
    "Validated Rows": Measure("SUM(Quality[Rows])", "#,0"),
}


def monthly_sales(data: Dataset) -> dict[str, int]:
    totals: Counter[str] = Counter({day[:7]: 0 for day in confirmed_sales_days(data)})
    for row in data.records("Sales"):
        totals[str(row["Date"])[:7]] += net(row["Gross"], row["Discount"], row["Refund"])
    return dict(sorted(totals.items()))


def net(gross: str | int, discount: str | int, refund: str | int) -> int:
    return int(gross) - int(discount) - int(refund)


def complete_history(data: Dataset) -> bool:
    if not sales_complete(data) or not data.sales_control:
        return False
    recorded = data.sales_control
    first, last = date.fromisoformat(min(recorded)), date.fromisoformat(max(recorded))
    return (
        first.day == 1
        and (last.day >= 28 and (last.toordinal() + 1 <= date.max.toordinal()))
        and date.fromordinal(last.toordinal() + 1).day == 1
        and len(recorded) == (last - first).days + 1
    )


_SALES_SCOPE = "ISCROSSFILTERED(Product) || ISCROSSFILTERED(Customer) || ISFILTERED(Sales)"


def covered_dates(data: Dataset, fact: str, dimension: str) -> set[str]:
    """Find dates with exactly one record for every declared dimension key."""
    expected = {row[0] for row in data.rows.get(dimension, ())}
    if not expected:
        return set()
    keys_by_date: dict[str, set[int | str]] = defaultdict(set)
    duplicates: set[str] = set()
    for row in data.rows.get(fact, ()):
        day, key = str(row[0]), row[1]
        if key in keys_by_date[day]:
            duplicates.add(day)
        keys_by_date[day].add(key)
    return {day for day, keys in keys_by_date.items() if keys == expected and day not in duplicates}


def covers_sales_dates(data: Dataset, fact: str, dimension: str) -> bool:
    observed = {str(row[0]) for row in data.rows.get(fact, ())}
    return sales_complete(data) and observed == (data.sales_control or {}).keys() == covered_dates(
        data, fact, dimension
    )


def has_full_costs(data: Dataset) -> bool:
    return covers_sales_dates(data, "Expense", "Branch") and covers_sales_dates(
        data, "Marketing", "Campaign"
    )


def measures(data: Dataset) -> dict[str, Measure]:
    if not sales_complete(data):
        return {"Validated Rows": BASE["Validated Rows"]}
    result = dict(BASE)
    if has_full_costs(data):
        result.update(
            {
                "Total Cost": Measure(
                    f"IF({_SALES_SCOPE} || ISCROSSFILTERED(Branch) || ISCROSSFILTERED(Campaign) "
                    "|| ISFILTERED(Expense) || ISFILTERED(Marketing), "
                    "BLANK(), [Cost of Goods] + DIVIDE(SUM(Expense[Operating]) + "
                    "SUM(Marketing[Spend]), 100))"
                ),
                "Net Profit": Measure(
                    "IF(NOT ISBLANK([Total Cost]), [Total Revenue] - [Total Cost])"
                ),
                "Profit Margin": Measure("DIVIDE([Net Profit], [Total Revenue])", "0.0%"),
            }
        )
    if covers_sales_dates(data, "Budget", "Branch"):
        result["Budget Revenue"] = Measure(
            f"IF({_SALES_SCOPE} || ISFILTERED(Budget), BLANK(), "
            "DIVIDE(SUM(Budget[RevenueTarget]), 100))"
        )
        result["Budget Variance"] = Measure(
            "IF(NOT ISBLANK([Budget Revenue]), [Total Revenue] - [Budget Revenue])"
        )
    if covers_sales_dates(data, "Marketing", "Campaign"):
        result.update(
            {
                "Campaign Spend": Measure("DIVIDE(SUM(Marketing[Spend]), 100)"),
                "ROAS": Measure("DIVIDE(SUM(Marketing[AttributedRevenue]), SUM(Marketing[Spend]))"),
                "Customer Acquisition Cost": Measure(
                    "DIVIDE([Campaign Spend], SUM(Marketing[Acquired]))"
                ),
            }
        )
    if complete_history(data):
        for period in ("YTD", "MTD", "QTD"):
            result[f"Revenue {period}"] = Measure(
                f"TOTAL{period}([Total Revenue], 'Calendar'[Date])"
            )
        months = len(monthly_sales(data))
        contiguous = (
            "COUNTROWS(VALUES('Calendar'[Date])) = "
            "DATEDIFF(MIN('Calendar'[Date]), MAX('Calendar'[Date]), DAY) + 1"
        )
        for name, minimum, period in (("MoM Growth", 2, "MONTH"), ("YoY Growth", 13, "YEAR")):
            if months >= minimum:
                result[name] = Measure(
                    f"IF({contiguous}, VAR Prior = CALCULATE([Total Revenue], "
                    f"DATEADD('Calendar'[Date], -1, {period})) RETURN "
                    "DIVIDE([Total Revenue] - Prior, Prior))",
                    "0.0%",
                )
        if months >= 3:
            result["Rolling 3 Month Average"] = Measure(
                "VAR EndDay = EOMONTH(MAX(Sales[Date]), 0) "
                "VAR WindowStart = EOMONTH(EndDay,-3) + 1 "
                "VAR WindowDays = FILTER(ALL('Calendar'), 'Calendar'[Date] >= WindowStart && "
                "'Calendar'[Date] <= EndDay) VAR WindowMonths = CALCULATETABLE("
                "VALUES('Calendar'[YearMonth]), WindowDays) "
                "VAR FirstSale = CALCULATE(MIN(Sales[Date]), REMOVEFILTERS('Calendar')) "
                "RETURN IF(FirstSale <= WindowStart, AVERAGEX(WindowMonths, "
                "VAR MonthKey = 'Calendar'[YearMonth] RETURN CALCULATE([Total Revenue], "
                "REMOVEFILTERS('Calendar'), 'Calendar'[YearMonth] = MonthKey)))"
            )
        if months >= 2:
            result["Customer Retention"] = Measure(
                "IF(HASONEVALUE('Calendar'[YearMonth]), "
                "VAR MonthStart = EOMONTH(MAX('Calendar'[Date]),-1) + 1 "
                "VAR MonthEnd = EOMONTH(MonthStart,0) "
                "VAR PriorStart = EOMONTH(MonthStart,-2) + 1 "
                "VAR CurrentSet = CALCULATETABLE(VALUES(Sales[CustomerID]), "
                "FILTER(ALL('Calendar'), 'Calendar'[Date] >= MonthStart && "
                "'Calendar'[Date] <= MonthEnd)) "
                "VAR PriorSet = CALCULATETABLE(VALUES(Sales[CustomerID]), "
                "FILTER(ALL('Calendar'), 'Calendar'[Date] >= PriorStart && "
                "'Calendar'[Date] < MonthStart)) "
                "RETURN IF(COUNTROWS(VALUES('Calendar'[Date])) = DAY(MonthEnd), "
                "DIVIDE(COUNTROWS(INTERSECT(CurrentSet, PriorSet)), COUNTROWS(PriorSet))))",
                "0.0%",
            )
    return result


def independent_totals(data: Dataset) -> dict[str, int]:
    """Reconcile accounting totals through an independent SQL aggregation."""
    revenue = sum(net(row[6], row[7], row[8]) for row in data.rows["Sales"])
    cogs = sum(int(row[9]) for row in data.rows["Sales"])
    operating = sum(int(row[2]) for row in data.rows.get("Expense", ()))
    spend = sum(int(row[2]) for row in data.rows.get("Marketing", ()))
    with closing(sqlite3.connect(":memory:")) as connection:
        connection.executescript(
            "CREATE TABLE sale(gross INTEGER, discount INTEGER, refund INTEGER, cogs INTEGER);"
            "CREATE TABLE expense(amount INTEGER); CREATE TABLE marketing(amount INTEGER);"
        )
        connection.executemany(
            "INSERT INTO sale VALUES (?, ?, ?, ?)", (row[6:10] for row in data.rows["Sales"])
        )
        connection.executemany(
            "INSERT INTO expense VALUES (?)", ((row[2],) for row in data.rows.get("Expense", ()))
        )
        connection.executemany(
            "INSERT INTO marketing VALUES (?)",
            ((row[2],) for row in data.rows.get("Marketing", ())),
        )
        check = connection.execute(
            "SELECT COALESCE(SUM(gross-discount-refund),0), COALESCE(SUM(cogs),0),"
            "(SELECT COALESCE(SUM(amount),0) FROM expense),"
            "(SELECT COALESCE(SUM(amount),0) FROM marketing), COUNT(*)"
            " FROM sale"
        ).fetchone()
    if check != (revenue, cogs, operating, spend, len(data.rows["Sales"])):
        raise BIError("independent_totals_mismatch")
    if not sales_complete(data):
        return {}
    values = {
        "revenue_minor": revenue,
        "cogs_minor": cogs,
        "gross_profit_minor": revenue - cogs,
        "orders": len(data.rows["Sales"]),
    }
    if has_full_costs(data):
        total_cost = cogs + operating + spend
        values.update(total_cost_minor=total_cost, net_profit_minor=revenue - total_cost)
    return values


def trends(data: Dataset) -> dict[str, object]:
    if not sales_complete(data):
        return {"status": "sales_coverage_unverified"}
    monthly = monthly_sales(data)
    values = list(monthly.values())
    center = (len(values) - 1) / 2
    denominator = sum((index - center) ** 2 for index in range(len(values)))
    # A descriptive least-squares slope; no extrapolation or causal interpretation.
    slope = sum((index - center) * value for index, value in enumerate(values))
    daily: Counter[str] = Counter()
    products: dict[int, list[int]] = defaultdict(lambda: [0, 0])
    customers: dict[int, list[int]] = defaultdict(lambda: [0, 0])
    for row in data.rows["Sales"]:
        amount = net(row[6], row[7], row[8])
        daily[str(row[1])] += amount
        product = products[int(row[2])]
        product[0] += amount
        product[1] += amount - int(row[9])
        customer = customers[int(row[3])]
        customer[0] += 1
        customer[1] += amount
    weekday: dict[int, list[int]] = defaultdict(list)
    for day, amount in daily.items():
        weekday[date.fromisoformat(day).weekday()].append(amount)
    centers = {key: median(series) for key, series in weekday.items()}
    scatters = {
        key: median(abs(value - centers[key]) for value in series)
        for key, series in weekday.items()
        if len(series) >= 8
    }
    anomalies: list[tuple[str, int, float]] = []
    for day, amount in daily.items():
        key = date.fromisoformat(day).weekday()
        mad = scatters.get(key)
        if mad:
            score = 0.67448975 * (amount - centers[key]) / mad
            if abs(score) >= 3.5:
                anomalies.append((day, amount, round(score, 2)))
    ranked = sorted(products, key=lambda key: (-products[key][0], key))
    cumulative = 0
    total = sum(values)
    abc: list[tuple[int, int, int, str]] = []
    for key in ranked:
        label = (
            "A" if cumulative * 100 < total * 80 else "B" if cumulative * 100 < total * 95 else "C"
        )
        cumulative += products[key][0]
        revenue, profit = products[key]
        abc.append((key, revenue, profit, label))
    median_frequency = median((row[0] for row in customers.values())) if customers else 0
    median_value = median((row[1] for row in customers.values())) if customers else 0
    segments = Counter(
        ("high_frequency" if frequency >= median_frequency else "low_frequency")
        + ("_high_value" if amount >= median_value else "_low_value")
        for frequency, amount in customers.values()
    )
    budget: Counter[str] = Counter()
    for budget_date, _, target in data.rows.get("Budget", ()):
        budget[str(budget_date)[:7]] += int(target)
    campaign: dict[int, list[int]] = defaultdict(lambda: [0, 0, 0])
    if covers_sales_dates(data, "Marketing", "Campaign"):
        for _, campaign_id, spend, attributed, acquired in data.rows["Marketing"]:
            for index, value in enumerate((spend, attributed, acquired)):
                campaign[int(campaign_id)][index] += int(value)
    return {
        "monthly_revenue_minor": monthly,
        "trend_minor_per_month": round(slope / denominator, 2) if denominator else None,
        "anomalies": sorted(anomalies, key=lambda item: (-abs(item[2]), item[0]))[:50],
        "product_abc": abc[:50],
        "pareto_share_top_20_percent": (
            round(sum(products[key][0] for key in ranked[: (len(ranked) + 4) // 5]) / total, 5)
            if total
            else None
        ),
        "customer_frequency_value_segments": dict(sorted(segments.items())),
        "budget_variance_minor": (
            {month: monthly[month] - budget[month] for month in monthly}
            if covers_sales_dates(data, "Budget", "Branch")
            else None
        ),
        "campaign": {
            key: {
                "spend_minor": spent,
                "attributed_minor": attributed,
                "acquired": acquired,
                "roas": round(attributed / spent, 4) if spent else None,
                "cac_minor": round(spent / acquired) if acquired else None,
            }
            for key, (spent, attributed, acquired) in sorted(campaign.items())[:50]
        },
        "scenario_revenue_minor": {
            pct: round(total * (100 + pct) / 100) for pct in range(-20, 21, 5)
        },
    }


class ForecastPoint(TypedDict):
    month: str
    estimate_minor: int
    lower_minor: int
    upper_minor: int


class AvailableForecast(TypedDict):
    status: Literal["available"]
    method: str
    points: list[ForecastPoint]
    backtest_months: int
    backtest_mae_minor: float
    interval: str


class UnavailableForecast(TypedDict):
    status: Literal["insufficient_contiguous_history"]
    months_available: int


def forecast(data: Dataset, months: int = 3) -> AvailableForecast | UnavailableForecast:
    monthly = monthly_sales(data)
    if not 1 <= months <= 12:
        raise BIError("forecast_horizon_limit")
    if len(monthly) < 24 or not complete_history(data):
        return {"status": "insufficient_contiguous_history", "months_available": len(monthly)}
    values = list(monthly.values())
    errors = [actual - baseline for actual, baseline in zip(values[12:], values[:-12], strict=True)]
    errors = errors[-12:]
    year, month = map(int, next(reversed(monthly)).split("-"))
    points: list[ForecastPoint] = []
    for index, estimate in enumerate(values[-12:][:months], 1):
        next_year, next_month = divmod(year * 12 + month - 1 + index, 12)
        points.append(
            {
                "month": f"{next_year:04}-{next_month + 1:02}",
                "estimate_minor": estimate,
                "lower_minor": max(0, estimate + min(0, *errors)),
                "upper_minor": estimate + max(0, *errors),
            }
        )
    return {
        "status": "available",
        "method": "seasonal_naive_12",
        "points": points,
        "backtest_months": len(errors),
        "backtest_mae_minor": round(mean(map(abs, errors)), 2),
        "interval": (
            "Range based on observed residuals and zero; no probability coverage guarantee."
        ),
    }
