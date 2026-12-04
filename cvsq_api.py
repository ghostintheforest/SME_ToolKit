"""Read-only CVSQ VIN information API for Consult Eater.

Usage: python -m services.cvsq_api VIN
Uses the authenticated CVSQ Edge session; cookies stay in memory.
Retries a transient request failure once after a short delay.
"""

import json
import re
import sys
import time

import requests

from services.edge_session import ensure_edge, edge_context, find_tab, open_tab

HOST = 'https://cvsq-orchestrator-ui-app-889918314308.us-central1.run.app'
CVSQ_DOMAIN = 'cvsq-orchestrator-ui-app-889918314308.us-central1.run.app'
VIN_RE = re.compile(r'[A-HJ-NPR-Z0-9]{17}\Z')
RETRY_DELAY_SECONDS = 3
MAX_REQUEST_ATTEMPTS = 2
RETRYABLE_HTTP_STATUSES = {429, 500, 502, 503, 504}


def _parse_payload(data, vin):
    if not isinstance(data, dict) or str(data.get('vin', '')).upper() != vin:
        raise ValueError('CVSQ returned a missing or mismatched VIN.')
    if data.get('success') is not True:
        raise ValueError('CVSQ did not report a successful lookup: ' + str(data.get('errorMessage')))
    sequences = []
    for campaign in data.get('campaigns', []):
        if not isinstance(campaign, dict):
            continue
        modules = []
        for hardware in campaign.get('hardwares', []):
            if not isinstance(hardware, dict):
                continue
            modules.append({
                'module': hardware.get('ecuAcronym'),
                'ecu_id': hardware.get('ecuId'),
                'hardware_did': hardware.get('did'),
                'hardware_part_number': hardware.get('hardwarePartNumber'),
                'target_part_number': hardware.get('targetPartNumber'),
                'software': [
                    {'did': sw.get('did'), 'current': sw.get('current'), 'target': sw.get('next')}
                    for sw in hardware.get('softwares', []) if isinstance(sw, dict)
                ],
            })
        sequences.append({
            'name': campaign.get('name'),
            'estimated_time': campaign.get('estimatedActivationTimeSeconds'),
            'modules': modules,
        })
    return {
        'vin': vin,
        'total_update_time': data.get('totalUpdateTime'),
        'number_of_sequences': data.get('numberOfSequences'),
        'potentially_blocking_modules': data.get('potentiallyBlockingVSModules', []),
        'sequences': sequences,
    }


def get_vehicle_software(vin, timeout=12):
    """Fetch CVSQ VIN information, retrying only transient request failures.

    The existing authenticated Edge context is accessed once. Only CVSQ
    cookies are copied into an in-memory requests session, reused for the
    retry, and discarded when the session closes.
    """
    vin = str(vin or '').strip().upper()
    if not VIN_RE.fullmatch(vin):
        return {'status': 'error', 'message': 'Invalid VIN.', 'data': None}

    try:
        ensure_edge(start_url=HOST + '/home')
        with edge_context() as context:
            page = find_tab(context, HOST)
            if page is None:
                page = open_tab(context, HOST + '/home')
            page.wait_for_load_state('domcontentloaded', timeout=15000)
            cookies = context.cookies([HOST])

        with requests.Session() as session:
            for cookie in cookies:
                domain = cookie.get('domain', '').lstrip('.')
                if domain == CVSQ_DOMAIN:
                    session.cookies.set(
                        cookie['name'], cookie['value'],
                        domain=domain, path=cookie.get('path', '/'),
                    )

            for attempt in range(1, MAX_REQUEST_ATTEMPTS + 1):
                try:
                    response = session.get(
                        f'{HOST}/api/vininfo/{vin}',
                        headers={'Accept': 'application/json', 'Referer': HOST + '/home'},
                        timeout=timeout, allow_redirects=False,
                    )
                except (requests.Timeout, requests.ConnectionError):
                    if attempt < MAX_REQUEST_ATTEMPTS:
                        time.sleep(RETRY_DELAY_SECONDS)
                        continue
                    return {
                        'status': 'error',
                        'message': 'CVSQ network request failed or timed out after 2 attempts.',
                        'data': None,
                    }

                if response.status_code in (301, 302, 303, 307, 308, 401, 403):
                    return {
                        'status': 'error',
                        'message': 'CVSQ session is not authenticated or expired (HTTP %s).' % response.status_code,
                        'data': None,
                    }
                if response.status_code in RETRYABLE_HTTP_STATUSES and attempt < MAX_REQUEST_ATTEMPTS:
                    response.close()
                    time.sleep(RETRY_DELAY_SECONDS)
                    continue
                if response.status_code != 200:
                    return {
                        'status': 'error',
                        'message': 'CVSQ returned HTTP %s.' % response.status_code,
                        'data': None,
                    }
                if 'application/json' not in response.headers.get('Content-Type', '').lower():
                    return {
                        'status': 'error',
                        'message': 'CVSQ returned HTML or non-JSON data. Sign in within the Consult Eater Edge window and retry.',
                        'data': None,
                    }
                payload = response.json()
                return {
                    'status': 'success',
                    'message': 'CVSQ API data received.' + (' (attempt 2)' if attempt == 2 else ''),
                    'data': _parse_payload(payload, vin),
                }

    except requests.RequestException:
        return {'status': 'error', 'message': 'CVSQ network request failed or timed out.', 'data': None}
    except (ValueError, KeyError) as exc:
        return {'status': 'error', 'message': str(exc), 'data': None}
    except Exception as exc:
        return {
            'status': 'error',
            'message': 'Could not access authenticated Edge: ' + type(exc).__name__,
            'data': None,
        }


def main():
    if len(sys.argv) != 2:
        print('Usage: python -m services.cvsq_api VIN')
        return 2
    result = get_vehicle_software(sys.argv[1])
    print(json.dumps(result, indent=2))
    return 0 if result['status'] == 'success' else 1


if __name__ == '__main__':
    raise SystemExit(main())
