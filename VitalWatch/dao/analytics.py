"""Collection-based analytics; functions return ordinary lists/dictionaries."""
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone, timedelta

@dataclass(frozen=True)


class WardRiskSummary:
    ward_id: int
    patient_count: int
    open_alert_count: int
    risk_score: int

def get_patients_by_status(patients, status):
    return [p for p in patients if p.status.lower() == status.lower()]

def get_open_alert_count_by_severity(alerts):
    return dict(Counter((a.severity for a in alerts if a.status.lower() == 'open')))

def get_disconnected_devices(devices, stale_after=timedelta(minutes=5), now=None):
    now = now or datetime.now(timezone.utc)
    result = []
    for d in devices:
        seen = d.last_seen
        if seen.tzinfo is None:
            seen = seen.replace(tzinfo=timezone.utc)
        if d.status.lower() != 'active' or now - seen >= stale_after:
            result.append(d)
    return result

def get_highest_risk_wards(patients, alerts, top_n=5):
    ward_patients = defaultdict(list)
    for p in patients:
        ward_patients[p.ward_id].append(p)
    open_by_patient = Counter((a.patient_id for a in alerts if a.status.lower() == 'open'))
    rows = [WardRiskSummary(wid,
         len(ps),
         sum((open_by_patient[p.patient_id] for p in ps)),
         sum((open_by_patient[p.patient_id] * 3 for p in ps))) for wid,
        ps in ward_patients.items()]
    rows.sort(key=lambda x: (-x.risk_score, -x.open_alert_count, x.ward_id))
    if not rows:
        return []
    cutoff = rows[min(max(top_n, 1), len(rows)) - 1].risk_score
    return [r for r in rows if r.risk_score >= cutoff]
