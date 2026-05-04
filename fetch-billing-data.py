"""HOAi Billing Dashboard Data Fetcher (v3 — unified config).

Queries Supabase for call volume metrics and computes billing estimates
based on customer contracts in unified-financial-config.json.

Outputs grids for the dashboard:
  - daily_grid: per-company daily call counts + billing for the current month
  - monthly_volume: per-company monthly totals (6 months)
  - monthly_invoices: per-company monthly invoice estimates with credits
  - contracts: all contracts with lifecycle fields + utilization
  - contract_alerts: terminated, pushed go-lives, upcoming renewals, expired

Usage:
    python hoai-billing-dashboard/fetch-billing-data.py
    python hoai-billing-dashboard/fetch-billing-data.py --start 2026-03-01 --end 2026-03-31
"""

import json
import os
import sys
from datetime import datetime, timedelta

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

from supabase.queries import call_logs, management_companies


def load_config(name):
    config_path = os.path.join(os.path.dirname(__file__), name)
    with open(config_path, 'r') as f:
        return json.load(f)


def load_unified_config():
    config_path = os.path.join(os.path.dirname(__file__), '..', 'unified-financial-model', 'unified-financial-config.json')
    with open(config_path, 'r') as f:
        return json.load(f)


def safe_query(fn, *args, **kwargs):
    """Run a query function, returning None on error instead of crashing."""
    try:
        return fn(*args, **kwargs)
    except Exception as e:
        print(f"  WARN: {fn.__module__}.{fn.__name__} failed: {e}")
        return None


def _serialize_dates(obj):
    """Recursively convert date/datetime/Decimal objects to JSON-safe types."""
    if obj is None:
        return None
    if isinstance(obj, list):
        return [_serialize_dates(item) for item in obj]
    if isinstance(obj, dict):
        return {k: _serialize_dates(v) for k, v in obj.items()}
    if hasattr(obj, 'isoformat'):
        return obj.isoformat()
    if isinstance(obj, (int, float, str, bool)):
        return obj
    return str(obj)


def get_billing_params(company_name, contracts, packages):
    """Look up billing parameters for a company from unified config.

    Returns dict with package, included_calls, monthly_price, overage_rate
    or None if the company has no contract.
    """
    contract = contracts.get(company_name)
    if not contract:
        return None

    pkg_name = contract.get('package')
    if not pkg_name or pkg_name not in packages:
        return None

    pkg = packages[pkg_name]
    return {
        'package': pkg_name,
        'included_calls': contract.get('contracted_calls', pkg['included_calls']),
        'monthly_price': contract.get('carr', pkg['monthly_price'] * 12) / 12,
        'overage_rate': contract.get('overage_rate', pkg['overage_rate']),
    }


def compute_invoice(net_calls, billing_params):
    """Compute estimated invoice from net calls and billing params."""
    if not billing_params:
        return None
    included = billing_params['included_calls']
    monthly_price = billing_params['monthly_price']
    overage_rate = billing_params['overage_rate']
    overage_calls = max(0, net_calls - included)
    return round(monthly_price + overage_calls * overage_rate, 2)


def build_daily_grid(daily_volume, book_summary, contracts, packages, credits):
    """Build Tab 1 data: per-company daily call counts + billing columns."""
    companies = book_summary.get('companies', []) if book_summary else []

    error_by_company = {}
    for c in companies:
        error_by_company[c['company_name']] = int(c.get('error_calls', 0))

    company_days = {}
    if daily_volume:
        for row in daily_volume:
            name = row.get('company_name', '')
            date_str = str(row.get('date', '')).split('T')[0]
            total = int(row.get('total', 0))
            if name not in company_days:
                company_days[name] = {}
            company_days[name][date_str] = company_days[name].get(date_str, 0) + total

    grid = []
    for c in companies:
        name = c['company_name']
        total_calls = int(c.get('total_calls', 0))
        errors = error_by_company.get(name, 0)
        net = total_calls - errors

        # Check if contract is terminated
        contract = contracts.get(name, {})
        status = contract.get('status', 'active')

        billing_params = get_billing_params(name, contracts, packages)
        invoice = compute_invoice(net, billing_params) if status == 'active' else 0
        blended = round(invoice / net, 2) if invoice and net > 0 else None

        entry = {
            'company_name': name,
            'days': company_days.get(name, {}),
            'total': total_calls,
            'errors': errors,
            'net': net,
            'assigned': billing_params is not None,
            'status': status,
            'monthly_price': billing_params['monthly_price'] if billing_params else None,
            'overage_rate': billing_params['overage_rate'] if billing_params else None,
            'invoice': invoice,
            'blended': blended,
        }
        grid.append(entry)

    grid.sort(key=lambda x: x['total'], reverse=True)
    return grid


def build_monthly_volume(monthly_trend):
    """Build Tab 2 data: per-company monthly call totals."""
    company_months = {}
    for m in monthly_trend:
        month_key = m.get('month', '')
        for c in m.get('companies', []):
            name = c.get('company_name', '')
            total = int(c.get('total_calls', 0))
            if name not in company_months:
                company_months[name] = {}
            company_months[name][month_key] = total

    rows = []
    for name, months in company_months.items():
        rows.append({
            'company_name': name,
            'months': months,
            'total': sum(months.values()),
        })
    rows.sort(key=lambda x: x['total'], reverse=True)
    return rows


def build_monthly_invoices(monthly_trend, contracts, packages, credits_config):
    """Build Tab 3 data: per-company monthly invoice estimates with credits."""
    months_list = sorted(set(m.get('month', '') for m in monthly_trend))

    company_month_data = {}

    for m in monthly_trend:
        month_key = m.get('month', '')
        for c in m.get('companies', []):
            name = c.get('company_name', '')
            total = int(c.get('total_calls', 0))
            errors = int(c.get('error_calls', 0))
            net = total - errors

            contract = contracts.get(name, {})
            status = contract.get('status', 'active')
            term_date = contract.get('termination_date')

            # Zero out invoice for months after termination
            is_terminated_month = False
            if status == 'terminated' and term_date:
                term_month = term_date[:7]  # YYYY-MM
                if month_key > term_month:
                    is_terminated_month = True

            billing_params = get_billing_params(name, contracts, packages)
            invoice = compute_invoice(net, billing_params) if not is_terminated_month else 0

            credit_entry = credits_config.get(name, {}).get(month_key, {})
            credit_amount = credit_entry.get('amount', 0) if credit_entry else 0
            credit_reason = credit_entry.get('reason', '') if credit_entry else ''

            net_due = round(invoice - credit_amount, 2) if invoice is not None else None
            blended = round(net_due / net, 2) if net_due is not None and net > 0 else None

            if name not in company_month_data:
                company_month_data[name] = {}

            company_month_data[name][month_key] = {
                'calls': total,
                'errors': errors,
                'net': net,
                'invoice': invoice,
                'credit': credit_amount if credit_amount > 0 else None,
                'credit_reason': credit_reason if credit_reason else None,
                'net_due': net_due,
                'blended': blended,
                'assigned': billing_params is not None,
                'status': status,
            }

    rows = []
    for name, months in company_month_data.items():
        rows.append({
            'company_name': name,
            'months': months,
        })
    rows.sort(key=lambda x: sum(
        (v.get('calls', 0) for v in x['months'].values()), 0
    ), reverse=True)
    return rows


def build_contracts_grid(contracts, packages, monthly_volume):
    """Build contracts grid with lifecycle + utilization data."""
    today = datetime.now().strftime('%Y-%m-%d')
    today_dt = datetime.now()

    # Build volume lookup from monthly_volume rows
    vol_by_company = {}
    for row in monthly_volume:
        vol_by_company[row['company_name']] = row.get('months', {})

    grid = []
    for name, contract in contracts.items():
        pkg_name = contract.get('package', '')
        pkg = packages.get(pkg_name, {})
        status = contract.get('status', 'active')
        term_date = contract.get('termination_date')
        original_go_live = contract.get('original_go_live')
        contract_start = contract.get('contract_start', '')
        renewal_date = contract.get('renewal_date', '')

        # Days to renewal
        days_to_renewal = None
        if renewal_date and status == 'active':
            try:
                r_dt = datetime.strptime(renewal_date, '%Y-%m-%d')
                days_to_renewal = (r_dt - today_dt).days
            except ValueError:
                pass

        # Go-live status
        go_live_status = None
        days_pushed = 0
        if original_go_live and contract_start and original_go_live != contract_start:
            try:
                orig_dt = datetime.strptime(original_go_live, '%Y-%m-%d')
                actual_dt = datetime.strptime(contract_start, '%Y-%m-%d')
                days_pushed = (actual_dt - orig_dt).days
                go_live_status = f"Pushed {days_pushed}d" if days_pushed > 0 else "Pulled forward"
            except ValueError:
                pass
        elif original_go_live:
            go_live_status = "On Track"

        # Term completion % (for terminated contracts)
        term_pct = None
        if status == 'terminated' and term_date and contract_start:
            try:
                start_dt = datetime.strptime(contract_start, '%Y-%m-%d')
                end_dt = datetime.strptime(term_date, '%Y-%m-%d')
                term_months = contract.get('term_months', 12)
                planned_end = datetime(start_dt.year + term_months // 12, start_dt.month + term_months % 12, start_dt.day)
                total_days = (planned_end - start_dt).days
                served_days = (end_dt - start_dt).days
                term_pct = round((served_days / total_days) * 100, 1) if total_days > 0 else 0
            except (ValueError, OverflowError):
                pass

        # Recent month utilization
        vol_months = vol_by_company.get(name, {})
        recent_months = sorted(vol_months.keys())[-3:] if vol_months else []
        avg_calls = 0
        if recent_months:
            avg_calls = round(sum(vol_months[m] for m in recent_months) / len(recent_months))
        contracted_calls = contract.get('contracted_calls', pkg.get('included_calls', 0))
        utilization_pct = round((avg_calls / contracted_calls) * 100, 1) if contracted_calls > 0 else 0

        grid.append({
            'company_name': name,
            'package': pkg_name,
            'contracted_calls': contracted_calls,
            'carr': contract.get('carr', 0),
            'monthly_price': round(contract.get('carr', 0) / 12, 2),
            'overage_rate': contract.get('overage_rate', pkg.get('overage_rate', 0)),
            'contract_start': contract_start,
            'renewal_date': renewal_date,
            'term_months': contract.get('term_months', 12),
            'notes': contract.get('notes', ''),
            'status': status,
            'termination_date': term_date,
            'original_go_live': original_go_live,
            'days_to_renewal': days_to_renewal,
            'go_live_status': go_live_status,
            'days_pushed': days_pushed,
            'term_pct': term_pct,
            'avg_3mo_calls': avg_calls,
            'utilization_pct': utilization_pct,
        })

    grid.sort(key=lambda x: (0 if x['status'] == 'active' else 1, x['company_name']))
    return grid


def build_contract_alerts(contracts):
    """Build contract alert arrays."""
    today = datetime.now()
    today_str = today.strftime('%Y-%m-%d')
    alerts = {
        'terminated': [],
        'pushed_go_lives': [],
        'upcoming_renewals': [],
        'expired': [],
    }

    for name, contract in contracts.items():
        status = contract.get('status', 'active')
        renewal_date = contract.get('renewal_date', '')
        original_go_live = contract.get('original_go_live')
        contract_start = contract.get('contract_start', '')

        if status == 'terminated':
            alerts['terminated'].append({
                'company_name': name,
                'package': contract.get('package', ''),
                'carr': contract.get('carr', 0),
                'termination_date': contract.get('termination_date'),
            })

        if original_go_live and contract_start and original_go_live != contract_start:
            try:
                orig_dt = datetime.strptime(original_go_live, '%Y-%m-%d')
                actual_dt = datetime.strptime(contract_start, '%Y-%m-%d')
                days_pushed = (actual_dt - orig_dt).days
                if days_pushed > 0:
                    alerts['pushed_go_lives'].append({
                        'company_name': name,
                        'original_go_live': original_go_live,
                        'actual_start': contract_start,
                        'days_pushed': days_pushed,
                    })
            except ValueError:
                pass

        if status == 'active' and renewal_date:
            try:
                r_dt = datetime.strptime(renewal_date, '%Y-%m-%d')
                days_to = (r_dt - today).days
                if 0 < days_to <= 60:
                    alerts['upcoming_renewals'].append({
                        'company_name': name,
                        'renewal_date': renewal_date,
                        'days_to_renewal': days_to,
                        'carr': contract.get('carr', 0),
                    })
                elif days_to <= 0:
                    alerts['expired'].append({
                        'company_name': name,
                        'renewal_date': renewal_date,
                        'days_overdue': abs(days_to),
                        'carr': contract.get('carr', 0),
                    })
            except ValueError:
                pass

    # Sort each list
    alerts['upcoming_renewals'].sort(key=lambda x: x['days_to_renewal'])
    alerts['expired'].sort(key=lambda x: -x['days_overdue'])
    alerts['pushed_go_lives'].sort(key=lambda x: -x['days_pushed'])

    return alerts


def fetch_monthly_trend(start_date, months=6):
    """Fetch book summaries for past N months for billing history.

    Uses a cache file to avoid re-querying older months.
    """
    cache_path = os.path.join(os.path.dirname(__file__), 'data', 'billing-history.json')
    cache = {}
    if os.path.exists(cache_path):
        with open(cache_path, 'r') as f:
            cache = json.load(f)

    trend = []
    base = datetime.strptime(start_date, '%Y-%m-%d')

    for i in range(months):
        y = base.year
        m = base.month - i
        while m <= 0:
            m += 12
            y -= 1
        m_start = datetime(y, m, 1)
        if m == 12:
            m_end = datetime(y + 1, 1, 1)
        else:
            m_end = datetime(y, m + 1, 1)

        key = m_start.strftime('%Y-%m')
        m_start_str = m_start.strftime('%Y-%m-%d')
        m_end_str = m_end.strftime('%Y-%m-%d')

        is_current = (m_start.year == base.year and m_start.month == base.month)
        if key in cache and not is_current:
            trend.append(cache[key])
            continue

        print(f"  Fetching summary for {key}...")
        summary = safe_query(call_logs.get_book_summary, m_start_str, m_end_str)
        if summary:
            entry = {
                'month': key,
                'start': m_start_str,
                'end': m_end_str,
                'totals': _serialize_dates(summary.get('totals')),
                'companies': _serialize_dates(summary.get('companies')),
            }
            trend.append(entry)
            if not is_current:
                cache[key] = entry

    with open(cache_path, 'w') as f:
        json.dump(cache, f, indent=2, default=str)

    trend.sort(key=lambda x: x.get('month', ''))
    return trend


def fetch_all(start_date, end_date):
    """Fetch all billing dashboard data."""
    unified = load_unified_config()
    billing_config = load_config('billing-config.json')

    contracts = unified.get('voice', {}).get('customer_contracts', {})
    packages = unified.get('voice', {}).get('packages', {})
    credits_config = billing_config.get('credits', {})
    now = datetime.now()

    print(f"[{now.isoformat()}] Fetching billing dashboard data...")
    print(f"  Period: {start_date} to {end_date}")
    print(f"  Contracts loaded: {len(contracts)} from unified-financial-config.json")

    # 1. Book-wide summary
    print("  Fetching book summary...")
    book_summary = safe_query(call_logs.get_book_summary, start_date, end_date)

    # 2. Daily volume for daily grid
    print("  Fetching daily volume...")
    daily_volume = safe_query(call_logs.get_book_daily_volume, start_date, end_date)

    # 3. Monthly trend (past 6 months)
    history_months = billing_config.get('display', {}).get('history_months', 6)
    print(f"  Fetching {history_months}-month trend...")
    monthly_trend = fetch_monthly_trend(start_date, history_months)

    # Build date and month lists
    dates = sorted(set(
        str(r.get('date', '')).split('T')[0]
        for r in (daily_volume or [])
        if r.get('date')
    ))
    months = sorted(set(m.get('month', '') for m in monthly_trend))

    # 4. Build the grids
    print("  Building daily grid...")
    daily_grid = build_daily_grid(daily_volume, book_summary, contracts, packages, credits_config)

    print("  Building monthly volume grid...")
    monthly_volume = build_monthly_volume(monthly_trend)

    print("  Building monthly invoices grid...")
    monthly_invoices = build_monthly_invoices(monthly_trend, contracts, packages, credits_config)

    print("  Building contracts grid...")
    contracts_grid = build_contracts_grid(contracts, packages, monthly_volume)

    print("  Building contract alerts...")
    contract_alerts = build_contract_alerts(contracts)

    # 5. Aggregate totals
    totals = book_summary.get('totals', {}) if book_summary else {}

    payload = {
        'generated_at': now.isoformat(),
        'period': {'start': start_date, 'end': end_date},
        'dates': dates,
        'months': months,
        'daily_grid': _serialize_dates(daily_grid),
        'monthly_volume': _serialize_dates(monthly_volume),
        'monthly_invoices': _serialize_dates(monthly_invoices),
        'contracts': _serialize_dates(contracts_grid),
        'contract_alerts': _serialize_dates(contract_alerts),
        'totals': _serialize_dates(totals),
        'credits': credits_config,
    }

    return payload


def main():
    import argparse
    parser = argparse.ArgumentParser(description='Fetch HOAi billing dashboard data')
    parser.add_argument('--start', type=str, help='Start date (YYYY-MM-DD), default: 1st of current month')
    parser.add_argument('--end', type=str, help='End date (YYYY-MM-DD), default: today')
    args = parser.parse_args()

    now = datetime.now()
    start_date = args.start or datetime(now.year, now.month, 1).strftime('%Y-%m-%d')
    end_date = args.end or now.strftime('%Y-%m-%d')

    payload = fetch_all(start_date, end_date)

    out_path = os.path.join(os.path.dirname(__file__), 'data', 'billing-data.json')
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    with open(out_path, 'w') as f:
        json.dump(payload, f, indent=2, default=str)

    print(f"\n  Output: {out_path}")
    print(f"  Dates: {len(payload['dates'])} days")
    print(f"  Companies (daily): {len(payload['daily_grid'])}")
    print(f"  Companies (monthly): {len(payload['monthly_volume'])}")
    print(f"  Contracts: {len(payload['contracts'])}")
    alerts = payload['contract_alerts']
    alert_count = sum(len(v) for v in alerts.values())
    print(f"  Alerts: {alert_count} ({len(alerts['upcoming_renewals'])} renewals, {len(alerts['expired'])} expired, {len(alerts['terminated'])} terminated)")
    print(f"  Months: {len(payload['months'])}")
    print("  Done.")


if __name__ == '__main__':
    main()
