"""Offer call rooms conservatively across measurement and feature contract versions."""
from dataclasses import dataclass
from datetime import date, datetime, timezone
from math import log10

from domain import contracts, loops, recommendations, rooms, samples
from domain.contract import require_int, require_text


@dataclass(frozen=True)
class Observation:
    measured: float
    age: int
    compatible: bool
    basis: str


def latest_contract(conn, room_key):
    options = conn.execute(
        'SELECT ref FROM recommendations_current WHERE rooms_ref=? ORDER BY revision DESC,ref', (room_key,),
    )
    for row in options:
        choice = recommendations.read_live(conn, row['ref'])
        if choice is None:
            continue
        contract = contracts.read_live(conn, choice['contracts_ref'])
        measurement = samples.read_live(conn, contract['samples_ref'])
        loop = loops.read_live(conn, measurement['loops_ref'])
        if loop['rooms_ref'] == room_key:
            return contract, measurement, loop
    return None


def level(sample, contract, requested_version, requested_day):
    try:
        recorded = date.fromisoformat(sample['recorded_at'].split()[0])
    except ValueError:
        return Observation(0.0, 0, False, 'missing_capture_day')
    age = (requested_day - recorded).days
    unit = sample['unit'].lower()
    if age < 0:
        return Observation(0.0, age, False, 'measurement_from_future')
    if age > 7:
        return Observation(0.0, age, False, 'stale_measurement')
    if requested_version > contract['version']:
        return Observation(0.0, age, False, 'unsupported_contract')
    if unit == 'db':
        measured = float(sample['value'])
    elif unit == 'mv' and requested_version >= 3 and sample['value'] > 0:
        measured = 20 * log10(sample['value']) + 40.0
    else:
        return Observation(0.0, age, False, 'incompatible_measurement_unit')
    return Observation(measured, age, True, 'observed')


def search_loops(conn, body, role):
    people = require_int(body, 'people', 1, 100, default=2)
    version = require_int(body, 'feature_version', 1, 100, default=2)
    requested = require_text(body, 'as_of', limit=10, default=datetime.now(timezone.utc).date().isoformat())
    building = require_text(body, 'building', limit=80)
    try:
        day = date.fromisoformat(requested)
    except ValueError:
        return {'status': 'needs_review', 'reason': 'invalid_capture_day', 'confirmed': [], 'manual_check': []}
    verified = []
    fallbacks = []
    for row in conn.execute('SELECT ref FROM rooms_current WHERE building=? AND seats>=? ORDER BY ref', (building, people)):
        room = rooms.read_live(conn, row['ref'])
        if room is None:
            continue
        linked = latest_contract(conn, room['ref'])
        if linked is None:
            fallbacks.append({'room': room['ref'], 'reason': 'no_current_measurement'})
            continue
        contract, sample, loop = linked
        measure = level(sample, contract, version, day)
        if not measure.compatible:
            fallbacks.append({'room': room['ref'], 'reason': measure.basis, 'contract_version': contract['version']})
            continue
        if not 65 <= measure.measured <= 95 or loop['signal'] < 80:
            fallbacks.append({'room': room['ref'], 'reason': 'outside_hearing_operating_range'})
            continue
        verified.append({'room': room['ref'], 'contract_version': contract['version'], 'observation_revision': sample['revision'],
                         'calibrated_level': round(measure.measured, 2), 'sample_age_days': measure.age})
    verified.sort(key=lambda item: (abs(item['calibrated_level'] - 80), item['room']))
    return {'status': 'verified' if verified else ('manual_check' if fallbacks else 'unavailable'),
            'confirmed': verified, 'manual_check': fallbacks}
