"""Ford PTS Software Verification probe and reusable Consult Eater service.

Standalone: python services/fsa_api.py --probe VIN FSA VID YEAR
For future integration, pass an existing verification tab as page=.
"""

import argparse
import json
import re
from collections.abc import Mapping
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlparse

BASE_DIR = Path(__file__).resolve().parents[1]
BASE_URL = "https://www.fordtechservice.dealerconnection.com"
VERIFICATION_PATH = "/FSASoftwareVerification"
VERIFICATION_PAGE = BASE_URL + VERIFICATION_PATH
ENDPOINT_PATH = VERIFICATION_PATH + "/FsaVerificationFunc"
FSA_ENDPOINT = BASE_URL + ENDPOINT_PATH
PROFILE_DIR = BASE_DIR / "ford_browser_profile"
VIN_PATTERN = r"[A-HJ-NPR-Z0-9]{17}"
FSA_PATTERN = r"[0-9]{2}[A-Z]{1,2}[0-9]{1,2}"
DEALER_CODE = "USA4Ford"


class LoginRequired(Exception):
    pass


class VehicleInfoRequired(Exception):
    pass


def validate_vin(vin):
    vin = str(vin).strip().upper()
    if not re.fullmatch(VIN_PATTERN, vin):
        raise ValueError("Invalid VIN format.")
    return vin


def validate_fsa(fsa):
    fsa = str(fsa).strip().upper()
    if not re.fullmatch(FSA_PATTERN, fsa):
        raise ValueError("Invalid FSA format.")
    return fsa


def validate_vehicle_parameters(vid, model_year):
    vid, model_year = str(vid).strip(), str(model_year).strip()
    if not re.fullmatch(r"[0-9]+", vid):
        raise VehicleInfoRequired("A numeric VID (PTS MasterId) is required.")
    if not re.fullmatch(r"[0-9]{4}", model_year):
        raise VehicleInfoRequired("A four-digit model year is required.")
    return vid, model_year


def build_url(vin, fsa, vid=None, model_year=None):
    """Legacy URL builder for inspection only; the lookup submits the PTS form."""
    params = {"vin": validate_vin(vin), "data": validate_fsa(fsa),
              "language": "EN", "dealerCode": DEALER_CODE, "idsFlag": "false"}
    if vid is not None:
        params["vid"] = str(vid)
    if model_year is not None:
        params["modelYear"] = str(model_year)
    return FSA_ENDPOINT + "?" + urlencode(params)


def parse_fsa_response(raw):
    if not isinstance(raw, list):
        raise ValueError("Unexpected verification response format.")
    extra = raw[3] if len(raw) > 3 else None
    if isinstance(extra, str):
        try:
            extra = json.loads(extra)
        except (ValueError, RecursionError):
            pass
    return {"flag": raw[0] if raw else None,
            "modules": raw[1] if len(raw) > 1 else [],
            "codes": raw[2] if len(raw) > 2 else [],
            "fsa_response": extra, "raw": raw}


def _ford_url(parsed):
    return (parsed.scheme.lower() == "https"
            and parsed.netloc.lower() == urlparse(BASE_URL).netloc.lower())


def _matches_verification(url, vin, fsa):
    parsed = urlparse(url)
    if not _ford_url(parsed) or parsed.path.rstrip("/").lower() != ENDPOINT_PATH.lower():
        return False
    query = parse_qs(parsed.query, keep_blank_values=True)
    return ([v.upper() for v in query.get("vin", [])] == [vin]
            and [v.upper() for v in query.get("data", [])] == [fsa])


COMPLETE = "Complete"
NOT_COMPLETE = "Not Complete"
UNABLE = "Unable to verify"


def decode_svc_inputs(payload, expected_vin):
    """Return (VID, model year) from the matching PTS DecodeVehicle response."""
    if not isinstance(payload, Mapping):
        raise ValueError("PTS vehicle decode response is not an object.")
    vin = str(expected_vin).strip().upper()
    if not vin or str(payload.get("Vin", "")).strip().upper() != vin:
        raise ValueError("PTS vehicle decode VIN does not match the active vehicle.")
    info = payload.get("DecodedInfo")
    vid = str(info.get("MasterId", "")).strip() if isinstance(info, Mapping) else ""
    year = str(payload.get("ModelYear", "")).strip()
    if not vid.isascii() or not vid.isdecimal():
        raise ValueError("PTS vehicle decode did not return a numeric MasterId.")
    if len(year) != 4 or not year.isascii() or not year.isdecimal():
        raise ValueError("PTS vehicle decode did not return a four-digit ModelYear.")
    return vid, year


def classify_svc_status(raw, vin, fsa):
    """Classify a response only after the caller matches its request to VIN/FSA."""
    vin = str(vin).strip().upper()
    fsa = str(fsa).strip().upper()
    if not vin or not fsa or not isinstance(raw, list) or not raw:
        return UNABLE

    # This short body has no echoed VIN/FSA. The caller must match the request.
    if len(raw) == 3:
        flag, modules, results = raw
        if (flag is False and modules == ["APIM"] and isinstance(results, list)
                and len(results) == 1 and type(results[0]) is int and results[0] == 1):
            return NOT_COMPLETE
        return UNABLE

    if len(raw) < 4:
        return UNABLE
    extra = raw[3]
    if isinstance(extra, str):
        try:
            extra = json.loads(extra)
        except (ValueError, RecursionError):
            return UNABLE
    detail = extra.get("FSAResponse") if isinstance(extra, Mapping) else None
    if not isinstance(detail, Mapping):
        return UNABLE
    if (str(detail.get("VIN", "")).strip().upper() != vin
            or str(detail.get("FSANumber", "")).strip().upper() != fsa):
        return UNABLE
    status = str(detail.get("status", "")).strip().casefold()
    if status == "complete" and raw[0] is True and detail.get("FSAStatus") is True:
        return COMPLETE
    return UNABLE


class FsaClient:
    def __init__(self, headless=False, *, page=None):
        self._pw = None
        self.context = None
        if page is not None:
            self.page = page
            return

        # Only the standalone probe owns this browser. A supplied tab is borrowed.
        from playwright.sync_api import sync_playwright

        PROFILE_DIR.mkdir(parents=True, exist_ok=True)
        self._pw = sync_playwright().start()
        try:
            self.context = self._pw.chromium.launch_persistent_context(
                user_data_dir=str(PROFILE_DIR), channel="msedge", headless=headless)
            self.page = self.context.pages[0] if self.context.pages else self.context.new_page()
        except Exception:
            self.close()
            raise

    def open_verification_page(self, vin, vid=None, model_year=None):
        vid, model_year = validate_vehicle_parameters(vid, model_year)
        query = urlencode({"vin": vin, "vid": vid, "modelYear": model_year})
        self.page.goto(VERIFICATION_PAGE + "?" + query,
                       wait_until="domcontentloaded", timeout=60000)
        parsed = urlparse(self.page.url)
        if not _ford_url(parsed):
            raise LoginRequired("Sign in to PTS before checking verification.")
        if parsed.path.rstrip("/").lower() != VERIFICATION_PATH.lower():
            raise VehicleInfoRequired("PTS did not open the Software Verification Form.")
        self.page.get_by_text("Software Verification Form", exact=False).first.wait_for(timeout=15000)

    def find_fsa_input(self):
        labeled = self.page.get_by_label("Field Service Action Number", exact=False)
        if labeled.count() == 1 and labeled.is_visible() and labeled.is_editable():
            return labeled
        inputs = self.page.locator("input[type='text']:visible, input:not([type]):visible")
        matches, empty = [], []
        for i in range(inputs.count()):
            field = inputs.nth(i)
            if not field.is_editable():
                continue
            name = " ".join(field.get_attribute(a) or "" for a in ("id", "name", "placeholder")).lower()
            if any(term in name for term in ("dealer", "wdc", "vin")):
                continue
            if any(term in name for term in ("fsa", "recall", "program", "action")):
                matches.append(field)
            if not field.input_value().strip():
                empty.append(field)
        if len(matches) == 1:
            return matches[0]
        if not matches and len(empty) == 1:
            return empty[0]
        return None

    def populate_form(self, vin, fsa):
        text = self.page.locator("body").inner_text().upper()
        if not re.search(r"(?<![A-Z0-9])" + re.escape(vin) + r"(?![A-Z0-9])", text):
            raise VehicleInfoRequired("The verification page did not display the expected VIN.")
        field = self.find_fsa_input()
        if field is None:
            raise VehicleInfoRequired("Unable to uniquely identify the FSA input.")
        field.fill(fsa)
        if field.input_value().strip().upper() != fsa:
            raise RuntimeError("The FSA input was not populated correctly.")

    def submit_verification(self, vin, fsa):
        with self.page.expect_response(lambda response: _matches_verification(response.url, vin, fsa),
                                       timeout=45000) as captured:
            self.page.get_by_role("button", name="Submit", exact=True).click()
        response = captured.value
        if response.status in (401, 403):
            raise LoginRequired("PTS did not authorize the verification request.")
        if response.status != 200:
            raise RuntimeError(f"PTS returned HTTP {response.status}.")
        try:
            raw = response.json()
        except ValueError:
            raise RuntimeError("PTS did not return verification JSON.") from None
        query = parse_qs(urlparse(response.url).query)
        return {"raw": raw, "vid": query.get("vid", [None])[0],
                "modelYear": query.get("modelYear", [None])[0]}

    def verify(self, vin, fsa, vid=None, model_year=None):
        vin, fsa = validate_vin(vin), validate_fsa(fsa)
        vid, model_year = validate_vehicle_parameters(vid, model_year)
        self.open_verification_page(vin, vid, model_year)
        self.populate_form(vin, fsa)
        network = self.submit_verification(vin, fsa)
        raw = network["raw"]
        result = parse_fsa_response(raw) if isinstance(raw, list) else {"raw": raw}
        status = (classify_svc_status(raw, vin, fsa)
                  if (network["vid"], network["modelYear"]) == (vid, model_year)
                  else UNABLE)
        result.update(vin=vin, fsa=fsa, vid=network["vid"], modelYear=network["modelYear"],
                      svc_status=status)
        return result, "network"

    def probe(self, vin, fsa, vid, year):
        result, _ = self.verify(vin, fsa, vid, year)
        print(f"SVC: {result['svc_status']}")
        return result

    def close(self):
        context, pw = self.context, self._pw
        self.context = self._pw = None
        try:
            if context is not None:
                context.close()
        finally:
            if pw is not None:
                pw.stop()


def verify_captured_vin(captured_vin, consultation_fsa, vid=None, model_year=None, *,
                        page=None, decode_payload=None):
    """Verify through an existing signed-in tab, or use the standalone profile."""
    vin, fsa = validate_vin(captured_vin), validate_fsa(consultation_fsa)
    if decode_payload is not None:
        decoded_vid, decoded_year = decode_svc_inputs(decode_payload, vin)
        if ((vid is not None and str(vid).strip() != decoded_vid)
                or (model_year is not None and str(model_year).strip() != decoded_year)):
            raise VehicleInfoRequired("Supplied VID or model year conflicts with PTS decode.")
        vid, model_year = decoded_vid, decoded_year
    vid, model_year = validate_vehicle_parameters(vid, model_year)
    client = FsaClient(page=page)
    try:
        result, method = client.verify(vin, fsa, vid, model_year)
        return {"status": "success", "vin": vin, "fsa": fsa, "method": method,
                "svc_status": result["svc_status"], "result": result}
    finally:
        client.close()


def login():
    client = FsaClient()
    try:
        client.page.goto(BASE_URL)
        input("Complete Ford login, then press Enter...")
    finally:
        client.close()


def main(argv=None):
    parser = argparse.ArgumentParser(description="Check Ford PTS software verification status.")
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("--login", action="store_true", help="Sign in to the standalone Edge profile.")
    modes.add_argument("--probe", nargs=4, metavar=("VIN", "FSA", "VID", "YEAR"),
                       help="Read the status for a vehicle and FSA.")
    args = parser.parse_args(argv)
    try:
        if args.login:
            login()
        else:
            vin, fsa, vid, year = args.probe
            result = verify_captured_vin(vin, fsa, vid, year)
            print(f"SVC: {result['svc_status']}")
            return 1 if result["svc_status"] == UNABLE else 0
    except (ValueError, LoginRequired, VehicleInfoRequired, RuntimeError) as error:
        print(f"SVC: {UNABLE}. {error}")
        return 1
    except Exception as error:
        # Browser errors can contain private URLs and VINs, so do not print their messages.
        print(f"SVC: {UNABLE}. {type(error).__name__}.")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
