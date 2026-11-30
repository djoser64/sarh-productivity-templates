import glob
import json
import os
import random
import time
import requests
from datetime import datetime, timezone

OPENROUTER_API_KEY = os.environ.get("OPENROUTER_API_KEY")
MODEL = os.environ.get("SEO_MODEL", "openrouter/free")
FALLBACK_MODEL = os.environ.get("SEO_FALLBACK_MODEL", "meta-llama/llama-3-8b-instruct:free")
LOG_FILE = "seo-memory/experiments-log.json"

REPO_URL = "https://github.com/djoser64/sarh-productivity-templates"
# A clear, descriptive User-Agent is less likely to be blocked by Cloudflare
USER_AGENT = f"SARH-SEO-Agent/1.0 (+{REPO_URL})"

MAX_RETRIES = int(os.environ.get("SEO_MAX_RETRIES", "3"))
RETRY_BASE_DELAY = float(os.environ.get("SEO_RETRY_BASE_DELAY", "2.0"))
RETRYABLE_STATUS = {403, 429, 500, 502, 503, 504}


def load_log():
    if os.path.exists(LOG_FILE):
        with open(LOG_FILE, "r", encoding="utf-8") as f:
            try:
                return json.load(f)
            except json.JSONDecodeError:
                return []
    return []


def save_log(logs):
    os.makedirs(os.path.dirname(LOG_FILE), exist_ok=True)
    with open(LOG_FILE, "w", encoding="utf-8") as f:
        json.dump(logs, f, indent=2, ensure_ascii=False)


def get_product_pages():
    pages = []
    for folder in [
        "excel-templates",
        "notion-templates",
        "notion-make-automation",
        "desktop-apps",
    ]:
        if os.path.exists(folder):
            pages.extend(glob.glob(f"{folder}/*.md"))
    return pages


def _parse_error_body(raw):
    """Turn an OpenRouter/Cloudflare error body into a readable message."""
    if not raw or not raw.strip():
        return "<empty response body>"
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return raw.strip()[:1000]
    if isinstance(data, dict):
        err = data.get("error")
        if isinstance(err, dict):
            msg = err.get("message") or raw
            code = err.get("code")
            return f"{msg} (code: {code})" if code else msg
        if isinstance(err, str):
            return err
    return raw.strip()[:1000]


def _sleep_backoff(attempt):
    delay = RETRY_BASE_DELAY * (2 ** attempt)
    time.sleep(delay + random.uniform(0, delay * 0.25))


def _http_json(url, data=None, headers=None, timeout=90, method=None):
    """Perform an HTTP request using requests and return parsed JSON, with retries."""
    http_method = method or ("POST" if data is not None else "GET")
    last_err = None

    for attempt in range(MAX_RETRIES):
        try:
            if http_method.upper() == "POST":
                resp = requests.post(url, json=data, headers=headers, timeout=timeout)
            else:
                resp = requests.get(url, headers=headers, timeout=timeout)

            # Check if status code is in retryable list (e.g., 403 from Cloudflare)
            if resp.status_code in RETRYABLE_STATUS:
                detail = _parse_error_body(resp.text)
                err = RuntimeError(f"HTTP {resp.status_code} from {url}: {detail}")
                last_err = err
                if attempt == MAX_RETRIES - 1:
                    raise err
                print(f"[retry {attempt + 1}/{MAX_RETRIES}] {err}")
                _sleep_backoff(attempt)
                continue

            # Raise for other 4xx errors
            resp.raise_for_status() 
            return resp.json()

        except requests.exceptions.HTTPError as exc:
            resp = exc.response
            detail = _parse_error_body(resp.text)
            err = RuntimeError(f"HTTP {resp.status_code} from {url}: {detail}")
            last_err = err
            if resp.status_code not in RETRYABLE_STATUS or attempt == MAX_RETRIES - 1:
                raise err from exc
            print(f"[retry {attempt + 1}/{MAX_RETRIES}] {err}")
            _sleep_backoff(attempt)
        except requests.exceptions.RequestException as exc:
            err = RuntimeError(f"Could not reach {url}: {exc}")
            last_err = err
            if attempt == MAX_RETRIES - 1:
                raise err from exc
            print(f"[retry {attempt + 1}/{MAX_RETRIES}] {err}")
            _sleep_backoff(attempt)

    if last_err is not None:
        raise last_err
    raise RuntimeError(f"Request to {url} failed without a captured exception")


def _openrouter_headers():
    return {
        "Authorization": f"Bearer {OPENROUTER_API_KEY}",
        "Content-Type": "application/json",
        "User-Agent": USER_AGENT,
        "HTTP-Referer": REPO_URL,
        "X-Title": "SARH SEO Agent",
    }


def check_key_health():
    """Verify the API key is active and has remaining quota before doing work."""
    if not OPENROUTER_API_KEY:
        raise RuntimeError("Missing OPENROUTER_API_KEY repository secret")

    url = "https://openrouter.ai/api/v1/auth/key"
    try:
        data = _http_json(url, headers=_openrouter_headers(), timeout=20, method="GET")
    except RuntimeError as exc:
        raise RuntimeError(f"OpenRouter key health check failed: {exc}") from exc

    info = (data or {}).get("data") or {}
    if info.get("is_active") is False:
        raise RuntimeError("OpenRouter API key is inactive or disabled")

    usage = info.get("usage")
    limit = info.get("limit")
    remaining = info.get("limit_remaining")
    
    print(
        f"OpenRouter key OK (label={info.get('label')!r}, usage={usage}, "
        f"limit={limit}, remaining={remaining})"
    )


def call_openrouter(prompt, model):
    if not OPENROUTER_API_KEY:
        raise RuntimeError("Missing OPENROUTER_API_KEY repository secret")

    url = "https://openrouter.ai/api/v1/chat/completions"
    data = {
        "model": model,
        "messages": [
            {
                "role": "system",
                "content": (
                    "You are an expert technical SEO copywriter. Optimize the"
                    " Markdown product page for Google search. Preserve the"
                    " document's structure and keep ALL existing URLs,"
                    " especially payhip.com links and GitHub download links."
                    " Return only the optimized Markdown page."
                ),
            },
            {"role": "user", "content": prompt},
        ],
    }

    result = _http_json(url, data=data, headers=_openrouter_headers(), timeout=90)
    try:
        return result["choices"][0]["message"]["content"].strip()
    except (KeyError, IndexError, TypeError) as exc:
        raise RuntimeError(
            f"Unexpected OpenRouter response: {json.dumps(result)[:1000]}"
        ) from exc


def optimize_page(prompt):
    """Try the primary model, then fall back. Returns (model_used, content)."""
    models = []
    for m in [MODEL, FALLBACK_MODEL]:
        if m and m not in models:
            models.append(m)

    last_err = None
    for i, model in enumerate(models):
        try:
            print(f"Calling OpenRouter with model={model}")
            content = call_openrouter(prompt, model)
            return model, content
        except RuntimeError as exc:
            last_err = exc
            if i < len(models) - 1:
                print(f"Model {model} failed: {exc}\nFalling back to {models[i + 1]}")
            else:
                print(f"Model {model} failed: {exc}")

    raise last_err or RuntimeError("No OpenRouter model succeeded")


def main():
    if not OPENROUTER_API_KEY:
        raise RuntimeError("Missing OPENROUTER_API_KEY repository secret")

    check_key_health()

    pages = get_product_pages()
    if not pages:
        raise RuntimeError("No product pages found")

    logs = load_log()
    recent = [e["file"] for e in logs[-5:] if "file" in e]
    candidates = [p for p in pages if p not in recent] or pages
    target = random.choice(candidates)

    with open(target, "r", encoding="utf-8") as f:
        original = f.read()

    if "payhip.com" not in original:
        raise RuntimeError(f"Selected page does not contain a Payhip URL: {target}")

    used_model, updated = optimize_page(f"Optimize this product page:\n\n{original}")

    if "payhip.com" not in updated:
        raise RuntimeError("OpenRouter response removed the Payhip URL")
    if len(updated) <= 200:
        raise RuntimeError("OpenRouter response was unexpectedly short")

    with open(target, "w", encoding="utf-8") as f:
        f.write(updated.rstrip() + "\n")

    logs.append({
        "date": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
        "file": target,
        "model": used_model,
    })
    save_log(logs)
    print(f"Updated {target} using {used_model}")


if __name__ == "__main__":
    main()
