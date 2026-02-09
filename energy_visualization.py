#!/usr/bin/env python3
"""
Energy Consumption Visualization Script

Reads half-hourly energy consumption data from Excel and generates
an interactive HTML dashboard with multiple visualizations and statistics.
"""

import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots
import plotly.express as px
from pandas.tseries.holiday import USFederalHolidayCalendar
from datetime import datetime, timedelta
import sys
import webbrowser
from pathlib import Path

FLAT_RATE = 0.166

DOMINION_RATE = {
    "weekdays": {
        "summer": {  # May 1 - Sep 30
            "super_off_peak": {
                "times": ["00:00-05:00"],
                "price": 0.123404,
            },
            "off_peak": {
                "times": ["05:00-15:00", "18:00-24:00"],
                "price": 0.141285,
            },
            "on_peak": {
                "times": ["15:00-18:00"],
                "price": 0.300333,
            },
        },
        "winter": {  # Oct 1 - Apr 30
            "super_off_peak": {
                "times": ["00:00-05:00"],
                "price": 0.139447,
            },
            "off_peak": {
                "times": ["05:00-06:00", "09:00-17:00", "20:00-24:00"],
                "price": 0.145670,
            },
            "on_peak": {
                "times": ["06:00-09:00", "17:00-20:00"],
                "price": 0.260856,
            },
        },
    },
    "weekends_holidays": {
        "summer": {
            "super_off_peak": {
                "times": ["00:00-05:00"],
                "price": 0.123404,
            },
            "off_peak": {
                "times": ["05:00-24:00"],
                "price": 0.141285,
            },
        },
        "winter": {
            "super_off_peak": {
                "times": ["00:00-05:00"],
                "price": 0.139447,
            },
            "off_peak": {
                "times": ["05:00-24:00"],
                "price": 0.145670,
            },
        },
    },
}


def _time_to_minutes(time_str):
    """Convert HH:MM time into minutes from midnight."""
    hh, mm = time_str.split(":")
    return int(hh) * 60 + int(mm)


def _in_time_range(minute_of_day, time_range):
    """Check whether minute-of-day is inside a HH:MM-HH:MM range."""
    start_str, end_str = time_range.split("-")
    start_min = _time_to_minutes(start_str)
    end_min = _time_to_minutes(end_str)
    return start_min <= minute_of_day < end_min


def _season_for_date(ts):
    """Return summer/winter season key for tariff lookup."""
    return "summer" if 5 <= ts.month <= 9 else "winter"


def _period_and_rate(ts, holiday_dates):
    """Return TOU period and rate for a timestamp."""
    is_weekend_or_holiday = ts.weekday() >= 5 or ts.normalize() in holiday_dates
    day_key = "weekends_holidays" if is_weekend_or_holiday else "weekdays"
    season = _season_for_date(ts)
    schedule = DOMINION_RATE[day_key][season]
    minute_of_day = ts.hour * 60 + ts.minute

    for period_name, cfg in schedule.items():
        for time_range in cfg["times"]:
            if _in_time_range(minute_of_day, time_range):
                return period_name, cfg["price"]

    raise ValueError(f"No tariff period match for timestamp {ts}")


def calculate_weekly_payments(df):
    """Calculate weekly flat and TOU payment estimates."""
    print("Calculating weekly payment estimates...")

    enriched = df.copy()
    start_date = enriched["datetime"].min().normalize()
    end_date = enriched["datetime"].max().normalize()

    us_holidays = USFederalHolidayCalendar().holidays(start=start_date, end=end_date)
    holiday_dates = set(us_holidays)

    periods = []
    rates = []
    for ts in enriched["datetime"]:
        period, rate = _period_and_rate(ts, holiday_dates)
        periods.append(period)
        rates.append(rate)

    enriched["tou_period"] = periods
    enriched["tou_rate"] = rates
    enriched["flat_cost"] = enriched["kwh"] * FLAT_RATE
    enriched["tou_cost"] = enriched["kwh"] * enriched["tou_rate"]
    enriched["week_start"] = (
        enriched["datetime"].dt.normalize()
        - pd.to_timedelta(enriched["datetime"].dt.dayofweek, unit="D")
    )

    enriched["sop_kwh"] = enriched["kwh"].where(enriched["tou_period"] == "super_off_peak", 0.0)
    enriched["op_kwh"] = enriched["kwh"].where(enriched["tou_period"] == "off_peak", 0.0)
    enriched["peak_kwh"] = enriched["kwh"].where(enriched["tou_period"] == "on_peak", 0.0)
    enriched["sop_cost"] = enriched["tou_cost"].where(enriched["tou_period"] == "super_off_peak", 0.0)
    enriched["op_cost"] = enriched["tou_cost"].where(enriched["tou_period"] == "off_peak", 0.0)
    enriched["peak_cost"] = enriched["tou_cost"].where(enriched["tou_period"] == "on_peak", 0.0)

    weekly = (
        enriched.groupby("week_start", as_index=False)
        .agg(
            total_consumption_kwh=("kwh", "sum"),
            flat_rate_price=("flat_cost", "sum"),
            super_off_peak_kwh=("sop_kwh", "sum"),
            off_peak_kwh=("op_kwh", "sum"),
            peak_kwh=("peak_kwh", "sum"),
            price_for_sop=("sop_cost", "sum"),
            price_for_op=("op_cost", "sum"),
            price_for_p=("peak_cost", "sum"),
            total_price=("tou_cost", "sum"),
        )
        .sort_values("week_start")
    )

    print(f"  Calculated {len(weekly)} weekly rows")
    return weekly


def create_payment_visualizations(weekly_payments):
    """Create payment comparison charts and summary insights."""
    print("Creating payment visualizations...")

    payments = weekly_payments.copy().sort_values("week_start")
    payments["delta"] = payments["flat_rate_price"] - payments["total_price"]
    payments["week_label"] = payments["week_start"].dt.strftime("%Y-%m-%d")

    # Weekly cost comparison
    fig_weekly_cost = go.Figure()
    fig_weekly_cost.add_trace(go.Bar(
        x=payments["week_label"],
        y=payments["flat_rate_price"],
        name="Flat Rate",
        marker_color="#1f77b4",
        hovertemplate="w/c %{x}<br>Flat: $%{y:.2f}<extra></extra>"
    ))
    fig_weekly_cost.add_trace(go.Bar(
        x=payments["week_label"],
        y=payments["total_price"],
        name="TOU",
        marker_color="#ff7f0e",
        hovertemplate="w/c %{x}<br>TOU: $%{y:.2f}<extra></extra>"
    ))
    fig_weekly_cost.update_layout(
        title="Weekly Bill: Flat vs TOU",
        xaxis_title="Week Commencing",
        yaxis_title="Cost ($)",
        barmode="group",
        height=420,
        template="plotly_white"
    )

    # Weekly savings (positive means TOU wins)
    colors = ["#2ca02c" if d >= 0 else "#d62728" for d in payments["delta"]]
    fig_weekly_delta = go.Figure(data=[go.Bar(
        x=payments["week_label"],
        y=payments["delta"],
        marker_color=colors,
        hovertemplate="w/c %{x}<br>Flat - TOU: $%{y:.2f}<extra></extra>"
    )])
    fig_weekly_delta.add_hline(y=0, line_width=1, line_color="#555", opacity=0.7)
    fig_weekly_delta.update_layout(
        title="Weekly Savings: Positive Means TOU Cheaper",
        xaxis_title="Week Commencing",
        yaxis_title="Savings ($)",
        height=380,
        template="plotly_white"
    )

    # Cumulative cost race
    payments["cum_flat"] = payments["flat_rate_price"].cumsum()
    payments["cum_tou"] = payments["total_price"].cumsum()
    fig_cumulative = go.Figure()
    fig_cumulative.add_trace(go.Scatter(
        x=payments["week_label"],
        y=payments["cum_flat"],
        mode="lines+markers",
        name="Flat Rate Cumulative",
        line=dict(color="#1f77b4", width=2),
        hovertemplate="w/c %{x}<br>Flat Cum: $%{y:.2f}<extra></extra>"
    ))
    fig_cumulative.add_trace(go.Scatter(
        x=payments["week_label"],
        y=payments["cum_tou"],
        mode="lines+markers",
        name="TOU Cumulative",
        line=dict(color="#ff7f0e", width=2),
        hovertemplate="w/c %{x}<br>TOU Cum: $%{y:.2f}<extra></extra>"
    ))
    fig_cumulative.update_layout(
        title="Cumulative Cost Race",
        xaxis_title="Week Commencing",
        yaxis_title="Cumulative Cost ($)",
        height=420,
        template="plotly_white"
    )

    total_flat = payments["flat_rate_price"].sum()
    total_tou = payments["total_price"].sum()
    total_delta = total_flat - total_tou
    tou_wins = int((payments["delta"] > 0).sum())
    flat_wins = int((payments["delta"] < 0).sum())
    ties = int((payments["delta"] == 0).sum())

    summary = {
        "total_flat": total_flat,
        "total_tou": total_tou,
        "total_delta": total_delta,
        "winner": "TOU" if total_delta > 0 else ("Flat" if total_delta < 0 else "Tie"),
        "tou_wins": tou_wins,
        "flat_wins": flat_wins,
        "ties": ties,
    }

    return [("Weekly Cost Comparison", fig_weekly_cost),
            ("Weekly Savings", fig_weekly_delta),
            ("Cumulative Cost", fig_cumulative)], summary


def load_energy_data(file_path):
    """
    Load and transform energy data from Excel file.

    Converts wide format (48 columns per day) to long format
    (one row per half-hour reading) with proper datetime index.

    Args:
        file_path: Path to Excel file

    Returns:
        DataFrame with columns: datetime, kwh, power_kw, hour, day_of_week, month
    """
    print(f"Loading data from {file_path}...")

    try:
        # Read Excel file
        df = pd.read_excel(file_path)
        print(f"  Loaded {len(df)} rows × {len(df.columns)} columns")

        # Validate structure
        if len(df.columns) < 51:
            raise ValueError(f"Expected at least 51 columns, got {len(df.columns)}")

        # Column C should be the date
        date_col = df.columns[2]

        # Columns D onwards (index 3-50) are the 48 half-hourly readings
        reading_cols = df.columns[3:51]

        if len(reading_cols) != 48:
            raise ValueError(f"Expected 48 reading columns, got {len(reading_cols)}")

        print(f"  Date range: {df[date_col].min()} to {df[date_col].max()}")

        # Transform to long format
        print("  Transforming data to long format...")
        records = []

        for _, row in df.iterrows():
            date = pd.to_datetime(row[date_col])

            for i, col in enumerate(reading_cols):
                # Each reading represents a half-hour period
                # Reading i corresponds to time starting at i * 30 minutes from midnight
                time_offset = timedelta(minutes=i * 30)
                timestamp = date + time_offset

                kwh = pd.to_numeric(row[col], errors='coerce')

                if pd.notna(kwh):
                    # Convert half-hourly kWh to instantaneous power (kW)
                    # kWh over 0.5 hours = kWh * 2 = kW
                    power_kw = kwh * 2

                    records.append({
                        'datetime': timestamp,
                        'kwh': kwh,
                        'power_kw': power_kw,
                        'hour': timestamp.hour,
                        'day_of_week': timestamp.dayofweek,
                        'day_name': timestamp.strftime('%A'),
                        'month': timestamp.month,
                        'month_name': timestamp.strftime('%B'),
                        'date': date.date()
                    })

        # Create DataFrame
        df_long = pd.DataFrame(records)
        df_long = df_long.sort_values('datetime').reset_index(drop=True)

        print(f"  Created {len(df_long)} half-hourly records")
        print(f"  Period: {df_long['datetime'].min()} to {df_long['datetime'].max()}")

        # Handle missing values
        missing_count = df_long['kwh'].isna().sum()
        if missing_count > 0:
            print(f"  Warning: {missing_count} missing values found, interpolating...")
            df_long['kwh'] = df_long['kwh'].interpolate(method='linear')
            df_long['power_kw'] = df_long['power_kw'].interpolate(method='linear')

        return df_long

    except FileNotFoundError:
        print(f"Error: File not found at {file_path}")
        sys.exit(1)
    except Exception as e:
        print(f"Error loading data: {e}")
        sys.exit(1)


def merge_energy_datasets(dataframes):
    """Merge multiple loaded datasets and deduplicate overlapping timestamps."""
    if not dataframes:
        raise ValueError("No datasets provided for merge")

    merged = pd.concat(dataframes, ignore_index=True)
    merged = merged.sort_values(["datetime", "source_order"]).reset_index(drop=True)

    duplicate_rows = int(merged.duplicated("datetime", keep=False).sum())
    conflict_count = int((merged.groupby("datetime")["kwh"].nunique() > 1).sum())

    # Keep latest source file values for overlapping timestamps
    deduped = merged.drop_duplicates("datetime", keep="last").copy()
    deduped = deduped.sort_values("datetime").reset_index(drop=True)
    if "source_order" in deduped.columns:
        deduped = deduped.drop(columns=["source_order"])

    meta = {
        "rows_before": len(merged),
        "rows_after": len(deduped),
        "duplicate_rows": duplicate_rows,
        "conflicting_timestamps": conflict_count,
        "start": deduped["datetime"].min(),
        "end": deduped["datetime"].max(),
    }
    return deduped, meta


def generate_combined_analysis_report(
    df,
    stats,
    weekly_payments,
    payment_summary,
    merge_meta,
    source_files,
    output_file="energy_analysis_all_data.md",
):
    """Generate markdown analysis for the merged all-data view."""
    print(f"Generating combined analysis report: {output_file}...")

    daily_totals = df.groupby("date")["kwh"].sum()
    peak_day = daily_totals.idxmax()
    low_day = daily_totals.idxmin()

    weekday_daily = (
        df.groupby(["date", "day_name"])["kwh"].sum().reset_index()
        .groupby("day_name")["kwh"].mean()
        .reindex(["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"])
    )
    best_weekday = weekday_daily.idxmax()
    worst_weekday = weekday_daily.idxmin()

    monthly_totals = df.groupby(df["datetime"].dt.to_period("M"))["kwh"].sum()
    top_months = monthly_totals.sort_values(ascending=False).head(3)

    yearly = df.groupby(df["datetime"].dt.year).agg(
        total_kwh=("kwh", "sum"),
        days=("date", "nunique"),
    )
    yearly["avg_daily_kwh"] = yearly["total_kwh"] / yearly["days"]

    weekly = weekly_payments.copy().sort_values("week_start")
    weekly["delta"] = weekly["flat_rate_price"] - weekly["total_price"]
    best_tou_week = weekly.loc[weekly["delta"].idxmax()]
    best_flat_week = weekly.loc[weekly["delta"].idxmin()]

    winner_text = (
        "TOU is cheaper overall"
        if payment_summary["winner"] == "TOU"
        else ("Flat is cheaper overall" if payment_summary["winner"] == "Flat" else "Flat and TOU are tied overall")
    )

    lines = [
        "# Energy Analysis (All Data)",
        "",
        "## Scope",
        f"- Input files: {len(source_files)}",
    ]
    for p in source_files:
        lines.append(f"- {p.name}")
    lines.extend([
        f"- Merged period: {merge_meta['start'].strftime('%Y-%m-%d %H:%M')} to {merge_meta['end'].strftime('%Y-%m-%d %H:%M')}",
        f"- Rows before merge: {merge_meta['rows_before']:,}",
        f"- Rows after de-duplication: {merge_meta['rows_after']:,}",
        f"- Overlapping rows removed: {merge_meta['duplicate_rows']:,}",
        f"- Conflicting overlaps: {merge_meta['conflicting_timestamps']:,}",
        "",
        "## Consumption Highlights",
        f"- Total consumption: {stats['total_kwh']:.2f} kWh",
        f"- Average daily consumption: {stats['avg_daily_kwh']:.2f} kWh/day",
        f"- Peak demand: {stats['peak_power_kw']:.2f} kW at {stats['peak_time'].strftime('%Y-%m-%d %H:%M')}",
        f"- Highest-usage day: {peak_day} ({daily_totals.max():.2f} kWh)",
        f"- Lowest-usage day: {low_day} ({daily_totals.min():.2f} kWh)",
        f"- Highest average weekday: {best_weekday} ({weekday_daily.max():.2f} kWh/day)",
        f"- Lowest average weekday: {worst_weekday} ({weekday_daily.min():.2f} kWh/day)",
        "",
        "## Top Consumption Months",
    ])
    for period, value in top_months.items():
        lines.append(f"- {period}: {value:.2f} kWh")

    lines.extend([
        "",
        "## Yearly Breakdown",
        "| Year | Total kWh | Days | Avg Daily kWh |",
        "|---|---:|---:|---:|",
    ])
    for year, row in yearly.iterrows():
        lines.append(
            f"| {year} | {row['total_kwh']:.2f} | {int(row['days'])} | {row['avg_daily_kwh']:.2f} |"
        )

    lines.extend([
        "",
        "## Tariff Comparison",
        f"- {winner_text}",
        f"- Flat total: ${payment_summary['total_flat']:.2f}",
        f"- TOU total: ${payment_summary['total_tou']:.2f}",
        f"- Difference (Flat - TOU): ${payment_summary['total_delta']:.2f}",
        f"- Weeks won: TOU {payment_summary['tou_wins']}, Flat {payment_summary['flat_wins']}, Ties {payment_summary['ties']}",
        f"- Best TOU week: w/c {best_tou_week['week_start'].strftime('%Y-%m-%d')} (saved ${best_tou_week['delta']:.2f})",
        f"- Best Flat week: w/c {best_flat_week['week_start'].strftime('%Y-%m-%d')} (TOU cost ${abs(best_flat_week['delta']):.2f} more)",
        "",
    ])

    report = "\n".join(lines)
    with open(output_file, "w", encoding="utf-8") as f:
        f.write(report)

    print(f"  Analysis report saved to {output_file}")
    return output_file, report


def calculate_statistics(df):
    """
    Calculate comprehensive energy consumption statistics.

    Args:
        df: DataFrame with energy data

    Returns:
        Dictionary of statistics
    """
    print("Calculating statistics...")

    stats = {
        'total_kwh': df['kwh'].sum(),
        'avg_daily_kwh': df.groupby('date')['kwh'].sum().mean(),
        'peak_power_kw': df['power_kw'].max(),
        'avg_power_kw': df['power_kw'].mean(),
        'total_days': df['date'].nunique(),
        'total_readings': len(df),
        'date_start': df['datetime'].min(),
        'date_end': df['datetime'].max(),
    }

    # Find peak demand time
    peak_idx = df['power_kw'].idxmax()
    stats['peak_time'] = df.loc[peak_idx, 'datetime']

    # Calculate by time of day
    hourly_avg = df.groupby('hour')['power_kw'].mean()
    stats['peak_hour'] = hourly_avg.idxmax()
    stats['lowest_hour'] = hourly_avg.idxmin()

    # Calculate by day of week (average daily total per weekday)
    daily_totals = df.groupby(['date', 'day_of_week'])['kwh'].sum().reset_index()
    daily_avg = daily_totals.groupby('day_of_week')['kwh'].mean()

    print(f"  Total consumption: {stats['total_kwh']:.2f} kWh")
    print(f"  Average daily: {stats['avg_daily_kwh']:.2f} kWh")
    print(f"  Peak power: {stats['peak_power_kw']:.2f} kW at {stats['peak_time']}")

    return stats


def create_visualizations(df, stats):
    """
    Create all Plotly visualizations.

    Args:
        df: DataFrame with energy data
        stats: Dictionary of statistics

    Returns:
        List of Plotly figure objects
    """
    print("Creating visualizations...")
    plots = []

    # 1. Time Series Plot
    print("  Creating time series plot...")
    fig_timeseries = go.Figure()
    fig_timeseries.add_trace(go.Scatter(
        x=df['datetime'],
        y=df['power_kw'],
        mode='lines',
        name='Power Demand',
        line=dict(color='#1f77b4', width=1),
        hovertemplate='<b>%{x}</b><br>Power: %{y:.2f} kW<extra></extra>'
    ))
    fig_timeseries.update_layout(
        title='Energy Consumption Over Time',
        xaxis_title='Date',
        yaxis_title='Power (kW)',
        hovermode='x unified',
        height=400,
        template='plotly_white'
    )
    plots.append(('Time Series', fig_timeseries))

    # 2. Daily Heatmap
    print("  Creating daily heatmap...")
    # Pivot data for heatmap
    heatmap_data = df.pivot_table(
        values='power_kw',
        index='hour',
        columns='date',
        aggfunc='mean'
    )

    fig_heatmap = go.Figure(data=go.Heatmap(
        z=heatmap_data.values,
        x=[str(d) for d in heatmap_data.columns],
        y=[f"{h:02d}:00" for h in heatmap_data.index],
        colorscale='YlOrRd',
        hovertemplate='Date: %{x}<br>Time: %{y}<br>Power: %{z:.2f} kW<extra></extra>'
    ))
    fig_heatmap.update_layout(
        title='Daily Consumption Heatmap',
        xaxis_title='Date',
        yaxis_title='Hour of Day',
        height=500,
        template='plotly_white'
    )
    plots.append(('Daily Heatmap', fig_heatmap))

    # 3. Hourly Pattern
    print("  Creating hourly pattern plot...")
    hourly_pattern = df.groupby('hour').agg({
        'power_kw': ['mean', 'std', 'min', 'max']
    }).reset_index()
    hourly_pattern.columns = ['hour', 'mean', 'std', 'min', 'max']

    fig_hourly = go.Figure()
    fig_hourly.add_trace(go.Scatter(
        x=hourly_pattern['hour'],
        y=hourly_pattern['mean'],
        mode='lines+markers',
        name='Average',
        line=dict(color='#2ca02c', width=2),
        hovertemplate='Hour: %{x}:00<br>Avg Power: %{y:.2f} kW<extra></extra>'
    ))
    fig_hourly.add_trace(go.Scatter(
        x=hourly_pattern['hour'],
        y=hourly_pattern['max'],
        mode='lines',
        name='Maximum',
        line=dict(color='#ff7f0e', width=1, dash='dash'),
        hovertemplate='Hour: %{x}:00<br>Max Power: %{y:.2f} kW<extra></extra>'
    ))
    fig_hourly.add_trace(go.Scatter(
        x=hourly_pattern['hour'],
        y=hourly_pattern['min'],
        mode='lines',
        name='Minimum',
        line=dict(color='#d62728', width=1, dash='dash'),
        hovertemplate='Hour: %{x}:00<br>Min Power: %{y:.2f} kW<extra></extra>'
    ))
    fig_hourly.update_layout(
        title='Average Power Consumption by Hour of Day',
        xaxis_title='Hour',
        yaxis_title='Power (kW)',
        xaxis=dict(tickmode='linear', tick0=0, dtick=2),
        height=400,
        template='plotly_white'
    )
    plots.append(('Hourly Pattern', fig_hourly))

    # 4. Weekly Pattern
    print("  Creating weekly pattern plot...")
    daily_totals = df.groupby(['date', 'day_name'])['kwh'].sum().reset_index()
    weekly_pattern = daily_totals.groupby('day_name')['kwh'].mean().reindex([
        'Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday'
    ])

    fig_weekly = go.Figure(data=[
        go.Bar(
            x=weekly_pattern.index,
            y=weekly_pattern.values,
            marker_color='#9467bd',
            hovertemplate='%{x}<br>Avg Consumption: %{y:.2f} kWh<extra></extra>'
        )
    ])
    fig_weekly.update_layout(
        title='Average Daily Consumption by Day of Week',
        xaxis_title='Day of Week',
        yaxis_title='Energy (kWh)',
        height=400,
        template='plotly_white'
    )
    plots.append(('Weekly Pattern', fig_weekly))

    # 5. Monthly Comparison
    print("  Creating monthly comparison plot...")
    monthly_data = df.groupby('month_name').agg({
        'kwh': 'sum',
        'date': 'nunique'
    }).reset_index()
    monthly_data['avg_daily'] = monthly_data['kwh'] / monthly_data['date']

    # Reorder by month
    month_order = ['January', 'February', 'March', 'April', 'May', 'June',
                   'July', 'August', 'September', 'October', 'November', 'December']
    monthly_data['month_name'] = pd.Categorical(
        monthly_data['month_name'],
        categories=month_order,
        ordered=True
    )
    monthly_data = monthly_data.sort_values('month_name')

    fig_monthly = make_subplots(specs=[[{"secondary_y": True}]])
    fig_monthly.add_trace(
        go.Bar(
            x=monthly_data['month_name'],
            y=monthly_data['kwh'],
            name='Total Consumption',
            marker_color='#8c564b',
            hovertemplate='%{x}<br>Total: %{y:.2f} kWh<extra></extra>'
        ),
        secondary_y=False
    )
    fig_monthly.add_trace(
        go.Scatter(
            x=monthly_data['month_name'],
            y=monthly_data['avg_daily'],
            name='Avg Daily',
            mode='lines+markers',
            line=dict(color='#e377c2', width=2),
            hovertemplate='%{x}<br>Avg Daily: %{y:.2f} kWh<extra></extra>'
        ),
        secondary_y=True
    )
    fig_monthly.update_layout(
        title='Monthly Consumption Comparison',
        xaxis_title='Month',
        height=400,
        template='plotly_white'
    )
    fig_monthly.update_yaxes(title_text='Total Energy (kWh)', secondary_y=False)
    fig_monthly.update_yaxes(title_text='Avg Daily (kWh)', secondary_y=True)
    plots.append(('Monthly Comparison', fig_monthly))

    return plots


def generate_html_dashboard(
    plots,
    stats,
    weekly_payments,
    payment_plots,
    payment_summary,
    output_file='energy_dashboard.html'
):
    """
    Generate a comprehensive HTML dashboard with all visualizations.

    Args:
        plots: List of (title, figure) tuples
        stats: Dictionary of statistics
        weekly_payments: DataFrame with weekly payment estimates
        payment_plots: List of payment plot tuples
        payment_summary: Payment summary dictionary
        output_file: Output HTML file path
    """
    print(f"Generating HTML dashboard: {output_file}...")

    # Create statistics HTML
    stats_html = f"""
    <div class="stats-container">
        <h2>Energy Consumption Summary</h2>
        <div class="stats-grid">
            <div class="stat-box">
                <div class="stat-value">{stats['total_kwh']:,.0f}</div>
                <div class="stat-label">Total kWh</div>
            </div>
            <div class="stat-box">
                <div class="stat-value">{stats['avg_daily_kwh']:.1f}</div>
                <div class="stat-label">Avg Daily kWh</div>
            </div>
            <div class="stat-box">
                <div class="stat-value">{stats['peak_power_kw']:.1f}</div>
                <div class="stat-label">Peak Power (kW)</div>
            </div>
            <div class="stat-box">
                <div class="stat-value">{stats['avg_power_kw']:.1f}</div>
                <div class="stat-label">Avg Power (kW)</div>
            </div>
            <div class="stat-box">
                <div class="stat-value">{stats['total_days']}</div>
                <div class="stat-label">Total Days</div>
            </div>
            <div class="stat-box">
                <div class="stat-value">{stats['peak_hour']}:00</div>
                <div class="stat-label">Peak Hour</div>
            </div>
        </div>
        <div class="period-info">
            Period: {stats['date_start'].strftime('%Y-%m-%d')} to {stats['date_end'].strftime('%Y-%m-%d')}<br>
            Peak Demand: {stats['peak_power_kw']:.2f} kW at {stats['peak_time'].strftime('%Y-%m-%d %H:%M')}
        </div>
    </div>
    """

    payment_rows = []
    for _, row in weekly_payments.iterrows():
        payment_rows.append(
            f"""
            <tr>
                <td>w/c {row['week_start'].strftime('%Y-%m-%d')}</td>
                <td>{row['total_consumption_kwh']:.2f}</td>
                <td>${row['flat_rate_price']:.2f}</td>
                <td>{row['super_off_peak_kwh']:.2f}</td>
                <td>{row['off_peak_kwh']:.2f}</td>
                <td>{row['peak_kwh']:.2f}</td>
                <td>${row['price_for_sop']:.2f}</td>
                <td>${row['price_for_op']:.2f}</td>
                <td>${row['price_for_p']:.2f}</td>
                <td>${row['total_price']:.2f}</td>
            </tr>
            """
        )

    winner_class = (
        "winner-tou" if payment_summary["winner"] == "TOU"
        else ("winner-flat" if payment_summary["winner"] == "Flat" else "winner-tie")
    )
    winner_text = (
        "TOU won overall"
        if payment_summary["winner"] == "TOU"
        else ("Flat won overall" if payment_summary["winner"] == "Flat" else "Overall tie")
    )

    weekly_payments_html = f"""
    <div class="payments-container">
        <h2>Weekly Payment Estimate</h2>
        <div class="rate-note">Flat rate used: ${FLAT_RATE:.3f} per kWh</div>
        <div class="winner-strip {winner_class}">
            <strong>{winner_text}</strong>:
            Flat ${payment_summary['total_flat']:.2f} vs TOU ${payment_summary['total_tou']:.2f}
            (difference ${abs(payment_summary['total_delta']):.2f})
            · Weeks won — TOU: {payment_summary['tou_wins']}, Flat: {payment_summary['flat_wins']}, Ties: {payment_summary['ties']}
        </div>
        <div class="table-wrap">
            <table class="payments-table">
                <thead>
                    <tr>
                        <th>w/c</th>
                        <th>Total Consumption</th>
                        <th>Flat Rate Price</th>
                        <th>Super Off Peak</th>
                        <th>Off Peak</th>
                        <th>Peak</th>
                        <th>Price for SOP</th>
                        <th>Price for OP</th>
                        <th>Price for P</th>
                        <th>Total Price</th>
                    </tr>
                </thead>
                <tbody>
                    {''.join(payment_rows)}
                </tbody>
            </table>
        </div>
    </div>
    """

    if not plots:
        raise ValueError("No plots were generated. Cannot build dashboard.")

    plotly_included = False

    # Generate payment plots HTML
    payment_plots_html = ""
    for title, fig in payment_plots:
        include_plotly = 'inline' if not plotly_included else False
        plotly_included = True
        payment_plots_html += (
            f'<div class="plot-container">\n'
            f'{fig.to_html(include_plotlyjs=include_plotly, full_html=False, div_id=title.replace(" ", "_"))}\n'
            f'</div>\n'
        )

    # Generate plot HTML
    plots_html = ""
    for i, (title, fig) in enumerate(plots):
        # Embed Plotly JS in the first figure only if it wasn't included in payment plots.
        include_plotly = 'inline' if (i == 0 and not plotly_included) else False
        if include_plotly == 'inline':
            plotly_included = True
        plots_html += (
            f'<div class="plot-container">\n'
            f'{fig.to_html(include_plotlyjs=include_plotly, full_html=False, div_id=title.replace(" ", "_"))}\n'
            f'</div>\n'
        )

    # Complete HTML
    html = f"""
<!DOCTYPE html>
<html>
<head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>Energy Consumption Dashboard</title>
    <style>
        * {{
            margin: 0;
            padding: 0;
            box-sizing: border-box;
        }}

        body {{
            font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Oxygen, Ubuntu, Cantarell, sans-serif;
            background-color: #f5f5f5;
            padding: 20px;
            line-height: 1.6;
        }}

        .container {{
            max-width: 1400px;
            margin: 0 auto;
            background-color: white;
            padding: 30px;
            border-radius: 8px;
            box-shadow: 0 2px 4px rgba(0,0,0,0.1);
        }}

        h1 {{
            color: #333;
            margin-bottom: 30px;
            text-align: center;
            font-size: 2.5em;
        }}

        h2 {{
            color: #444;
            margin-bottom: 20px;
            font-size: 1.5em;
        }}

        .stats-container {{
            margin-bottom: 40px;
            padding: 20px;
            background-color: #f9f9f9;
            border-radius: 8px;
        }}

        .stats-grid {{
            display: grid;
            grid-template-columns: repeat(auto-fit, minmax(200px, 1fr));
            gap: 20px;
            margin-bottom: 20px;
        }}

        .stat-box {{
            background-color: white;
            padding: 20px;
            border-radius: 8px;
            text-align: center;
            box-shadow: 0 1px 3px rgba(0,0,0,0.1);
        }}

        .stat-value {{
            font-size: 2em;
            font-weight: bold;
            color: #1f77b4;
            margin-bottom: 5px;
        }}

        .stat-label {{
            color: #666;
            font-size: 0.9em;
            text-transform: uppercase;
            letter-spacing: 0.5px;
        }}

        .period-info {{
            text-align: center;
            color: #666;
            padding: 15px;
            background-color: white;
            border-radius: 8px;
        }}

        .plot-container {{
            margin-bottom: 40px;
            background-color: white;
            padding: 20px;
            border-radius: 8px;
            box-shadow: 0 1px 3px rgba(0,0,0,0.1);
        }}

        .payments-container {{
            margin-bottom: 40px;
            padding: 20px;
            background-color: #f9f9f9;
            border-radius: 8px;
        }}

        .rate-note {{
            color: #555;
            margin-bottom: 12px;
            font-size: 0.95em;
        }}

        .winner-strip {{
            margin-bottom: 14px;
            padding: 12px 14px;
            border-radius: 8px;
            font-size: 0.95em;
            color: #222;
        }}

        .winner-tou {{
            background-color: #e7f6ea;
            border: 1px solid #bde4c6;
        }}

        .winner-flat {{
            background-color: #e8f0fb;
            border: 1px solid #bfd5f3;
        }}

        .winner-tie {{
            background-color: #f1f1f1;
            border: 1px solid #d6d6d6;
        }}

        .table-wrap {{
            overflow-x: auto;
            background-color: white;
            border-radius: 8px;
            box-shadow: 0 1px 3px rgba(0,0,0,0.1);
        }}

        .payments-table {{
            width: 100%;
            border-collapse: collapse;
            min-width: 1200px;
        }}

        .payments-table th,
        .payments-table td {{
            padding: 10px 12px;
            border-bottom: 1px solid #eee;
            text-align: right;
            white-space: nowrap;
        }}

        .payments-table th:first-child,
        .payments-table td:first-child {{
            text-align: left;
        }}

        .payments-table thead th {{
            background-color: #f3f6fb;
            color: #2c3e5e;
            position: sticky;
            top: 0;
            z-index: 1;
        }}

        .footer {{
            text-align: center;
            color: #999;
            margin-top: 40px;
            padding-top: 20px;
            border-top: 1px solid #eee;
        }}
    </style>
</head>
<body>
    <div class="container">
        <h1>Energy Consumption Dashboard</h1>

        {stats_html}
        {weekly_payments_html}
        {payment_plots_html}

        {plots_html}

        <div class="footer">
            Generated on {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}
        </div>
    </div>
</body>
</html>
"""

    # Write HTML file
    with open(output_file, 'w', encoding='utf-8') as f:
        f.write(html)

    print(f"  Dashboard saved to {output_file}")
    return output_file


def main():
    """Main execution function."""
    print("=" * 60)
    print("Energy Consumption Visualization")
    print("=" * 60)
    print()

    data_dir = Path("data")
    if not data_dir.exists():
        print(f"Error: data directory not found at {data_dir.resolve()}")
        sys.exit(1)

    excel_files = sorted(data_dir.glob("*.xlsx"))
    if not excel_files:
        print(f"Error: no Excel files found in {data_dir.resolve()}")
        sys.exit(1)

    dashboard_paths = []
    last_stats = None
    combined_parts = []

    print(f"Found {len(excel_files)} input files in {data_dir.resolve()}")
    print()

    for file_index, excel_file in enumerate(excel_files):
        print("-" * 60)
        print(f"Processing: {excel_file.name}")
        print("-" * 60)

        # Load data
        df = load_energy_data(excel_file)
        df_for_merge = df.copy()
        df_for_merge["source_file"] = excel_file.name
        df_for_merge["source_order"] = file_index
        combined_parts.append(df_for_merge)
        print()

        # Calculate statistics
        stats = calculate_statistics(df)
        print()

        # Create visualizations
        plots = create_visualizations(df, stats)
        print()

        # Calculate weekly payment estimates
        weekly_payments = calculate_weekly_payments(df)
        print()

        # Payment comparison visualizations and winner summary
        payment_plots, payment_summary = create_payment_visualizations(weekly_payments)
        print()

        # Generate one dashboard per source file
        output_file = f"energy_dashboard_{excel_file.stem}.html"
        dashboard_path = generate_html_dashboard(
            plots,
            stats,
            weekly_payments,
            payment_plots,
            payment_summary,
            output_file
        )
        dashboard_paths.append(dashboard_path)
        last_stats = stats
        print()

    print("-" * 60)
    print("Processing: all files combined")
    print("-" * 60)
    combined_df, merge_meta = merge_energy_datasets(combined_parts)
    print(
        f"Merged rows: {merge_meta['rows_before']:,} -> {merge_meta['rows_after']:,} "
        f"(overlap removed: {merge_meta['duplicate_rows']:,}, conflicts: {merge_meta['conflicting_timestamps']:,})"
    )
    print()

    combined_stats = calculate_statistics(combined_df)
    print()

    combined_plots = create_visualizations(combined_df, combined_stats)
    print()

    combined_weekly = calculate_weekly_payments(combined_df)
    print()

    combined_payment_plots, combined_payment_summary = create_payment_visualizations(combined_weekly)
    print()

    combined_dashboard = "energy_dashboard_all_data.html"
    combined_dashboard_path = generate_html_dashboard(
        combined_plots,
        combined_stats,
        combined_weekly,
        combined_payment_plots,
        combined_payment_summary,
        combined_dashboard,
    )
    dashboard_paths.append(combined_dashboard_path)

    analysis_report_path, _ = generate_combined_analysis_report(
        combined_df,
        combined_stats,
        combined_weekly,
        combined_payment_summary,
        merge_meta,
        excel_files,
        output_file="energy_analysis_all_data.md",
    )
    print()

    print("=" * 60)
    print("SUCCESS!")
    print("=" * 60)
    print("Dashboards created:")
    for path in dashboard_paths:
        print(f"  - {path}")
    if last_stats is not None:
        print(f"Last file total consumption: {last_stats['total_kwh']:,.0f} kWh over {last_stats['total_days']} days")
        print(f"Last file average daily: {last_stats['avg_daily_kwh']:.1f} kWh")
    print(f"Combined dashboard: {combined_dashboard_path}")
    print(f"Combined analysis report: {analysis_report_path}")
    print()
    print("Opening dashboard in browser...")

    # Open in browser
    try:
        webbrowser.open(f'file://{Path(combined_dashboard_path).absolute()}')
    except Exception as e:
        print(f"Could not open browser automatically: {e}")
        print("Please open one of the generated dashboards manually")


if __name__ == '__main__':
    main()
