"""Talks to the OmniConnect API: GET /calls and POST /calls.

Built-in Python only (no packages to install), and works on Python 3.6+,
so it can run on the FreePBX server as is.
"""
import json
import urllib.request

CALLS_PATH = "/api/pbx/v1/calls"


class ApiError(Exception):
    """The API didn't answer in time, couldn't be reached, or answered with an error."""


class OmniApi:
    def __init__(self, base_url, api_key, timeout=4.0, transport=None):
        """timeout: during a live call we wait at most 4 seconds (PBX_INTEGRATION_API.md, section 6).
        transport: only for tests (send the requests somewhere else)."""
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.timeout = timeout
        self._send = transport or self._send_http

    def _send_http(self, method, path, body):
        data = json.dumps(body).encode("utf-8") if body is not None else None
        request = urllib.request.Request(
            self.base_url + path, data=data, method=method,
            headers={"X-API-Key": self.api_key, "Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                return json.loads(response.read().decode("utf-8"))
        except Exception as error:  # timeout, refused, 401/403/404/500...
            # Only the error type: the request or answer may hold patient data.
            raise ApiError(type(error).__name__) from error

    def get_calls(self, limit=50):
        """The calls to place now (each one is a dict, as in the GET example in the PBX doc)."""
        return self._send("GET", "%s?limit=%d" % (CALLS_PATH, limit), None)["calls"]

    def post_event(self, body):
        """Report one event; the API answers what to say and do next."""
        return self._send("POST", CALLS_PATH, body)
