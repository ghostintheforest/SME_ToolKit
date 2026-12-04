"""Consult Eater: capture Vehicle History session dates from PTS's own request.

From the project root:
    python -m services.vehicle_history 1FTMF1CB8JKD43714

Open PTS Vehicle History first. While this script is listening, click Refresh
inside Vehicle History. Only session dates are read; no API request is sent.
"""

import argparse
import re
import time
from datetime import datetime, timezone
from urllib.parse import urlparse

from services.edge_session import edge_context

VIN_RE = re.compile(r'[A-HJ-NPR-Z0-9]{17}\Z')
ENDPOINT_PATH = '/FdspServiceProviderWeb/rest/event/v2/sessions/keys'
ENDPOINT_HOST = 'www.fdspcl.dealerconnection.com'


def _is_session_keys(response):
    parsed = urlparse(response.url)
    return (parsed.scheme == 'https'
            and parsed.netloc.lower() == ENDPOINT_HOST
            and parsed.path.lower() == ENDPOINT_PATH.lower()
            and response.request.method.upper() == 'POST')


def get_vehicle_history_dates(vin, timeout_seconds=30):
    """Listen for an existing PTS session-keys response, then return dates."""
    vin = (vin or '').strip().upper()
    if not VIN_RE.fullmatch(vin):
        return {'status': 'error', 'dates': [], 'message': 'Invalid VIN.'}

    try:
        with edge_context() as context:
            pages = list(context.pages)
            if not pages:
                return {'status': 'error', 'dates': [],
                        'message': 'No Edge pages found. Open PTS Vehicle History first.'}

            responses = []
            def listener(response):
                if _is_session_keys(response):
                    responses.append(response)

            # BrowserContext response events include requests from embedded frames.
            context.on('response', listener)
            try:
                print('Listening for Vehicle History refresh. Click Refresh in PTS now...', flush=True)
                deadline = time.monotonic() + timeout_seconds
                while not responses and time.monotonic() < deadline:
                    # Playwright sync event dispatch requires a running event loop.
                    pages[0].wait_for_timeout(250)
                if not responses:
                    return {'status': 'error', 'dates': [],
                            'message': 'Timed out waiting for the PTS sessions/keys response.'}
                response = responses[-1]
                if response.status != 200:
                    return {'status': 'error', 'dates': [],
                            'message': f'PTS session lookup returned HTTP {response.status}.'}
                try:
                    body = response.json()
                except Exception:
                    return {'status': 'error', 'dates': [],
                            'message': 'PTS session response was not readable JSON.'}
            finally:
                context.remove_listener('response', listener)
    except Exception as error:
        return {'status': 'error', 'dates': [],
                'message': f'Browser capture failed: {type(error).__name__}.'}

    if not isinstance(body, dict) or not isinstance(body.get('sessionKey'), list):
        return {'status': 'error', 'dates': [], 'message': 'Unexpected session-key response.'}

    dates = []
    for entry in body['sessionKey']:
        if not isinstance(entry, dict) or str(entry.get('vin', '')).upper() != vin:
            continue
        stamp = entry.get('timestamp')
        if type(stamp) is not int or stamp <= 0:
            continue
        try:
            utc_date = datetime.fromtimestamp(stamp / 1000, timezone.utc).date().isoformat()
        except (ValueError, OverflowError, OSError):
            continue
        dates.append({'timestamp': stamp, 'utc_date': utc_date})

    dates = sorted({item['timestamp']: item for item in dates}.values(),
                   key=lambda item: item['timestamp'], reverse=True)
    return {'status': 'success', 'dates': dates,
            'message': f'Captured {len(dates)} session date(s) for the requested VIN.'}


def main():
    parser = argparse.ArgumentParser(description='Capture PTS Vehicle History dates')
    parser.add_argument('vin', help='17-character vehicle VIN')
    args = parser.parse_args()
    result = get_vehicle_history_dates(args.vin)
    print(result['message'])
    for item in result['dates']:
        print(f"  {item['utc_date']} (timestamp: {item['timestamp']})")


if __name__ == '__main__':
    main()
