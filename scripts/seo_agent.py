import os
import json
import glob
import random
import urllib.request
import urllib.error
from datetime import datetime, timezone

OPENROUTER_API_KEY = os.environ.get("OPENROUTER_API_KEY")
MODEL = os.environ.get("SEO_MODEL", "qwen/qwen3-coder:free")
LOG_FILE = "seo-memory/experiments-log.json"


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
    for folder in ["excel-templates", "notion-templates", "notion-make-automation", "desktop-apps"]:
        if os.path.exists(folder):
            pages.extend(glob.glob(f"{folder}/*.md"))
    return pages


def call_openrouter(prompt):
    if not OPENROUTER_API_KEY:
        raise RuntimeError("Missing OPENROUTER_API_KEY repository secret")

    url = "https://openrouter.ai/api/v1/chat/completions"
    headers = {
        "Authorization": f"Bearer {OPENROUTER_API_KEY}",
        "Content-Type": "application/json",
        "HTTP-Referer": "https://github.com/djoser64/sarh-productivity-templates",
        "X-Title": "SARH SEO Agent",
    }
    data = {
        "model": MODEL,
        "messages": [
            {
                "role": "system",
                "content": (
                    "You are an expert technical SEO copywriter. Optimize the Markdown "
                    "product page for Google search. Preserve the document's structure "
                    "and keep ALL existing URLs, especially payhip.com links and GitHub "
                    "download links. Return only the optimized Markdown page."
                ),
            },
            {"role": "user", "content": prompt},
        ],
    }

    request = urllib.request.Request(
        url,
        data=json.dumps(data).encode("utf-8"),
        headers=headers,
        method="POST",
    )

    try:
        with urllib.request.urlopen(request, timeout=90) as response:
            result = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"OpenRouter returned HTTP {exc.code}: {detail}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"Could not reach OpenRouter: {exc.reason}") from exc

    try:
        return result["choices"][0]["message"]["content"].strip()
    except (KeyError, IndexError, TypeError) as exc:
        raise RuntimeError(f"Unexpected OpenRouter response: {json.dumps(result)[:1000]}") from exc


def main():
    if not OPENROUTER_API_KEY:
        raise RuntimeError("Missing OPENROUTER_API_KEY repository secret")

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

    updated = call_openrouter(f"Optimize this product page:\n\n{original}")
    if "payhip.com" not in updated:
        raise RuntimeError("OpenRouter response removed the Payhip URL")
    if len(updated) <= 200:
        raise RuntimeError("OpenRouter response was unexpectedly short")

    with open(target, "w", encoding="utf-8") as f:
        f.write(updated.rstrip() + "\n")

    logs.append({
        "date": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
        "file": target,
        "model": MODEL,
    })
    save_log(logs)
    print(f"Updated {target}")


if __name__ == "__main__":
    main()
