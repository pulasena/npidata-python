import io
import json
import threading
import time
import unittest
import urllib.error
from contextlib import redirect_stdout
from unittest.mock import patch

from npidata import (
    NpiApiError,
    NpiDataClient,
    NpiNotFoundError,
)
from npidata.cli import main as cli_main


ENROLLED_PROVIDER = {
    "npi": "1003000126",
    "enumeration_type": "NPI-1",
    "basic": {"first_name": "ARDALAN", "last_name": "ENKESHAFI", "status": "A"},
    "compliance": {
        "oig_leie_exclusion": {
            "excluded": False,
            "status": "CLEAR",
            "matches": [],
            "totalDbRecords": 84224,
        },
        "cms_pecos_eligibility": {
            "NPI": "1003000126",
            "LAST_NAME": "ENKESHAFI",
            "FIRST_NAME": "ARDALAN",
            "PARTB": "Y",
            "DME": "Y",
            "HHA": "Y",
            "PMD": "Y",
            "HOSPICE": "Y",
        },
    },
}

EXCLUDED_UNLISTED_PROVIDER = {
    "npi": "1003005315",
    "enumeration_type": "NPI-1",
    "basic": {"first_name": "ADAM", "last_name": "SMITH", "status": "A"},
    "compliance": {
        "oig_leie_exclusion": {
            "excluded": True,
            "status": "EXCLUDED",
            "matches": [{"npi": "1003005315", "excl_type": "1128a1"}],
            "totalDbRecords": 84224,
        },
        "cms_pecos_eligibility": {
            "note": "Not listed in CMS Order & Referring PECOS file or institutional NPI-2"
        },
    },
}

REDACTED_CLEAR_PROVIDER = {
    "npi": "1234567890",
    "status": "contact_redacted_by_provider",
    "oig_screening": {"excluded": False, "status": "CLEAR", "matches": []},
    "registry": "https://npidata.net",
}

REDACTED_EXCLUDED_PROVIDER = {
    "npi": "1234567891",
    "status": "contact_redacted_by_provider",
    "oig_screening": {"excluded": True, "status": "EXCLUDED", "matches": [{"npi": "1234567891"}]},
    "registry": "https://npidata.net",
}


class _FakeResponse:
    def __init__(self, payload: bytes, status: int = 200) -> None:
        self._payload = payload
        self.status = status

    def read(self) -> bytes:
        return self._payload

    def getcode(self) -> int:
        return self.status

    def __enter__(self) -> "_FakeResponse":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        return None


class TestNpiDataClient(unittest.TestCase):
    def test_get_provider_success_and_headers(self) -> None:
        seen_requests = []

        def fake_opener(req, timeout=None):
            seen_requests.append((req.full_url, dict(req.header_items()), timeout))
            return _FakeResponse(json.dumps(ENROLLED_PROVIDER).encode("utf-8"), 200)

        client = NpiDataClient(
            base_url="https://npidata.net/",
            timeout=5.5,
            user_agent="test-agent/1.0",
            opener=fake_opener,
        )
        result = client.get_provider("1003000126")
        self.assertEqual(result["npi"], "1003000126")
        self.assertEqual(len(seen_requests), 1)
        url, headers, timeout = seen_requests[0]
        self.assertEqual(url, "https://npidata.net/api/v1/npi/1003000126")
        self.assertEqual(headers["Accept"], "application/json")
        self.assertEqual(headers["User-agent"], "test-agent/1.0")
        self.assertEqual(timeout, 5.5)

    def test_invalid_npi_raises_value_error_without_http(self) -> None:
        called = False

        def fail_if_called(*args, **kwargs):
            nonlocal called
            called = True
            raise AssertionError("HTTP opener must not be called for invalid NPI")

        client = NpiDataClient(opener=fail_if_called)
        for bad in ("", "123456789", "12345678901", "100300012X", "abc", None):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    client.get_provider(bad)  # type: ignore[arg-type]
        self.assertFalse(called)
        for bad_timeout in (0, -1.5, float('nan'), float('inf'), float('-inf'), True):
            with self.subTest(bad_timeout=bad_timeout):
                with self.assertRaises(ValueError):
                    NpiDataClient(timeout=bad_timeout)  # type: ignore[arg-type]

    def test_not_found_raises_npi_not_found_error(self) -> None:
        def fake_opener(req, timeout=None):
            raise urllib.error.HTTPError(
                req.full_url,
                404,
                "Not Found",
                hdrs=None,
                fp=io.BytesIO(b'{"error":"NPI not found","npi":"0000000000"}'),
            )

        client = NpiDataClient(opener=fake_opener)
        with self.assertRaises(NpiNotFoundError) as ctx:
            client.get_provider("0000000000")
        self.assertEqual(ctx.exception.npi, "0000000000")

    def test_server_error_and_network_error_raise_api_error(self) -> None:
        def opener_503(req, timeout=None):
            raise urllib.error.HTTPError(
                req.full_url,
                503,
                "Service Unavailable",
                hdrs=None,
                fp=io.BytesIO(b"upstream busy"),
            )

        client_503 = NpiDataClient(opener=opener_503)
        with self.assertRaises(NpiApiError) as ctx:
            client_503.get_provider("1003000126")
        self.assertEqual(ctx.exception.status_code, 503)

        def opener_net(req, timeout=None):
            raise urllib.error.URLError("timed out")

        client_net = NpiDataClient(opener=opener_net)
        with self.assertRaises(NpiApiError) as ctx2:
            client_net.get_provider("1003000126")
        self.assertIsNone(ctx2.exception.status_code)

        def opener_bad_json(req, timeout=None):
            return _FakeResponse(b"not-json", 200)

        client_bad_json = NpiDataClient(opener=opener_bad_json)
        with self.assertRaises(NpiApiError):
            client_bad_json.get_provider("1003000126")

    def test_is_oig_excluded_normal_and_redacted(self) -> None:
        fixtures = {
            "1003000126": ENROLLED_PROVIDER,
            "1003005315": EXCLUDED_UNLISTED_PROVIDER,
            "1234567890": REDACTED_CLEAR_PROVIDER,
            "1234567891": REDACTED_EXCLUDED_PROVIDER,
        }

        def fake_opener(req, timeout=None):
            npi = req.full_url.rsplit("/", 1)[-1]
            return _FakeResponse(json.dumps(fixtures[npi]).encode("utf-8"), 200)

        client = NpiDataClient(opener=fake_opener)
        self.assertFalse(client.is_oig_excluded("1003000126"))
        self.assertTrue(client.is_oig_excluded("1003005315"))
        self.assertFalse(client.is_oig_excluded("1234567890"))
        self.assertTrue(client.is_oig_excluded("1234567891"))

    def test_get_pecos_eligibility_all_three_states(self) -> None:
        fixtures = {
            "1003000126": ENROLLED_PROVIDER,
            "1003005315": EXCLUDED_UNLISTED_PROVIDER,
            "1234567890": REDACTED_CLEAR_PROVIDER,
        }

        def fake_opener(req, timeout=None):
            npi = req.full_url.rsplit("/", 1)[-1]
            return _FakeResponse(json.dumps(fixtures[npi]).encode("utf-8"), 200)

        client = NpiDataClient(opener=fake_opener)

        # State 1: Enrolled individual with PARTB
        pecos_enrolled = client.get_pecos_eligibility("1003000126")
        self.assertIsInstance(pecos_enrolled, dict)
        self.assertEqual(pecos_enrolled["PARTB"], "Y")
        self.assertEqual(pecos_enrolled["NPI"], "1003000126")

        # State 2: Non-enrolled / NPI-2 note object -> None
        self.assertIsNone(client.get_pecos_eligibility("1003005315"))

        # State 3: Privacy-redacted profile (compliance omitted) -> None
        self.assertIsNone(client.get_pecos_eligibility("1234567890"))

    def test_batch_lookup_dedup_concurrency_cap_and_error_isolation(self) -> None:
        lock = threading.Lock()
        active = 0
        max_seen_active = 0
        calls = []

        def fake_opener(req, timeout=None):
            nonlocal active, max_seen_active
            npi = req.full_url.rsplit("/", 1)[-1]
            with lock:
                calls.append(npi)
                active += 1
                if active > max_seen_active:
                    max_seen_active = active
            try:
                time.sleep(0.02)
                if npi == "0000000000":
                    raise urllib.error.HTTPError(
                        req.full_url, 404, "Not Found", None, io.BytesIO(b"{}")
                    )
                if npi == "1003005315":
                    payload = EXCLUDED_UNLISTED_PROVIDER
                else:
                    payload = {**ENROLLED_PROVIDER, "npi": npi}
                return _FakeResponse(json.dumps(payload).encode("utf-8"), 200)
            finally:
                with lock:
                    active -= 1

        client = NpiDataClient(opener=fake_opener)
        inputs = [
            "1003000126",
            " 1003000126 ",
            "1003005315",
            "bad-npi",
            "0000000000",
            "1043204837",
            "1477886752",
            "1003005315",
            "1999999999",
        ]
        results = client.batch_lookup(inputs, max_workers=20)
        self.assertEqual(
            [r["npi"] for r in results],
            ["1003000126", "1003005315", "bad-npi", "0000000000", "1043204837", "1477886752", "1999999999"],
        )
        self.assertLessEqual(max_seen_active, 4)
        self.assertEqual(len(calls), 6)  # invalid NPI never hit HTTP; duplicates skipped

        by_npi = {r["npi"]: r for r in results}
        self.assertTrue(by_npi["1003000126"]["ok"])
        self.assertTrue(by_npi["1003005315"]["ok"])
        self.assertFalse(by_npi["bad-npi"]["ok"])
        self.assertEqual(by_npi["bad-npi"]["error_type"], "ValueError")
        self.assertFalse(by_npi["0000000000"]["ok"])
        self.assertEqual(by_npi["0000000000"]["error_type"], "NpiNotFoundError")

        self.assertEqual(client.batch_lookup([]), [])

    def test_edge_cases_whitespace_non_ascii_workers_and_partial_failures(self) -> None:
        seen_urls = []

        def fake_opener(req, timeout=None):
            seen_urls.append(req.full_url)
            npi = req.full_url.rsplit("/", 1)[-1]
            if npi == "0000000000":
                raise urllib.error.HTTPError(
                    req.full_url, 404, "Not Found", None, io.BytesIO(b"{}")
                )
            if npi == "9999999999":
                raise urllib.error.HTTPError(
                    req.full_url, 503, "Service Unavailable", None, io.BytesIO(b"busy")
                )
            return _FakeResponse(json.dumps({**ENROLLED_PROVIDER, "npi": npi}).encode("utf-8"), 200)

        client = NpiDataClient(opener=fake_opener)

        # Whitespace-padded valid NPI should be stripped and succeed
        padded = client.get_provider(" 1003000126 \n\t")
        self.assertEqual(padded["npi"], "1003000126")
        self.assertEqual(seen_urls[-1], "https://npidata.net/api/v1/npi/1003000126")

        # Non-ASCII Unicode digits must be rejected as ValueError without hitting HTTP
        calls_before = len(seen_urls)
        for bad in ("100300012a", "   ", "١٢٣٤٥٦٧٨٩٠", "१२३४٥٦٧٨٩٠", "１２３４５６７８９０"):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    client.get_provider(bad)
        self.assertEqual(len(seen_urls), calls_before, "Non-ASCII/invalid NPIs must not trigger HTTP")

        # max_workers=0, negative, and >4 should clamp cleanly; partial failures stay isolated
        for mw in (0, -3, 100):
            res = client.batch_lookup(
                ["1003000126", " 1003000126 ", "0000000000", "9999999999", "100300012a", "١٢٣٤٥٦٧٨٩٠", ""],
                max_workers=mw,
            )
            by_npi = {item["npi"]: item for item in res}
            self.assertTrue(by_npi["1003000126"]["ok"])
            self.assertEqual(by_npi["0000000000"]["error_type"], "NpiNotFoundError")
            self.assertEqual(by_npi["9999999999"]["error_type"], "NpiApiError")
            self.assertEqual(by_npi["100300012a"]["error_type"], "ValueError")
            self.assertEqual(by_npi["١٢٣٤٥٦٧٨٩٠"]["error_type"], "ValueError")
            self.assertEqual(by_npi[""]["error_type"], "ValueError")

    def test_cli_single_and_flags(self) -> None:
        def fake_get_provider(self_client, npi):
            if npi == "1003005315":
                return EXCLUDED_UNLISTED_PROVIDER
            return ENROLLED_PROVIDER

        with patch.object(NpiDataClient, "get_provider", fake_get_provider):
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = cli_main(["1003000126"])
            self.assertEqual(rc, 0)
            self.assertEqual(json.loads(buf.getvalue())["npi"], "1003000126")

            buf2 = io.StringIO()
            with redirect_stdout(buf2):
                rc2 = cli_main(["--oig-only", "1003005315"])
            self.assertEqual(rc2, 0)
            self.assertEqual(json.loads(buf2.getvalue()), {"npi": "1003005315", "oig_excluded": True})

            buf3 = io.StringIO()
            with redirect_stdout(buf3):
                rc3 = cli_main(["--pecos-only", "1003005315"])
            self.assertEqual(rc3, 0)
            self.assertEqual(json.loads(buf3.getvalue()), {"npi": "1003005315", "pecos_eligibility": None})


if __name__ == "__main__":
    unittest.main()
