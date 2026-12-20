"""Keep the Kaggle live encoder running: if the kernel is not running, push a new version."""
import json
import os
import sys
import urllib.error
import urllib.request

TOKEN = os.environ["KAGGLE_TOKEN"]
USER = "iirahal"
SLUG = "zi-radio-live"
API = "https://www.kaggle.com/api/v1"


def call(url, method="GET", body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(
        url, data=data, method=method,
        headers={"Authorization": "Bearer " + TOKEN, "Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=90) as r:
        raw = r.read().decode() or "{}"
    return json.loads(raw)


def main():
    st = call("%s/kernels/status?userName=%s&kernelSlug=%s" % (API, USER, SLUG))
    status = st.get("status")
    print("kernel status:", status, st.get("failureMessage") or "")
    if status in ("running", "queued"):
        print("already alive - nothing to do")
        return 0
    src = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "zi_radio.py")).read()
    body = {
        "slug": "%s/%s" % (USER, SLUG),
        "newTitle": "zi radio live",
        "text": src,
        "language": "python",
        "kernelType": "script",
        "isPrivate": True,
        "enableGpu": False,
        "enableTpu": False,
        "enableInternet": True,
        "datasetDataSources": [],
        "competitionDataSources": [],
        "kernelDataSources": [],
        "modelDataSources": [],
        "categoryIds": [],
        "sessionTimeoutSeconds": 43200,
    }
    res = call("%s/kernels/push" % API, "POST", body)
    print("pushed version", res.get("versionNumber"), res.get("url"), res.get("error") or "")
    return 0 if not res.get("error") else 1


if __name__ == "__main__":
    sys.exit(main())
