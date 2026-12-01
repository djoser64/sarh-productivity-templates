#!/usr/bin/env python3
"""
sync_gumroad.py
يجلب منتجات Gumroad عبر الـ API الرسمي (وليس scraping)، يقارنها بملف
data/gumroad-products.json، وعند وجود منتج جديد:
  1) ينشئ صفحة Markdown له داخل gumroad-templates/
  2) يحدّث قسم Gumroad داخل README.md بين العلامتين:
     <!-- GUMROAD:START -->  و  <!-- GUMROAD:END -->

ملاحظة: Gumroad "Sections" (الأقسام الخمسة التي أنشأتها في المتجر) غير
متاحة عبر الـ API الرسمي، لذلك كل منتج جديد يُنشأ هنا بعلامة
"Uncategorized" ويحتاج تصنيف يدوي لاحقًا - تمامًا مثل خطوة نقله
لقسم في واجهة Gumroad نفسها.

الأقسام المرجعية الخمسة في متجرك (للتذكير عند التصنيف اليدوي):
  - Business, CRM & Content Planners
  - Finance & Budget Trackers
  - Notion Life & Productivity OS
  - AI & Automation Systems
  - Desktop Applications (Windows Software Suite)
"""

import json
import os
import sys
from pathlib import Path

import requests

GUMROAD_ACCESS_TOKEN = os.environ.get("GUMROAD_ACCESS_TOKEN")
REPO_ROOT = Path(__file__).resolve().parent.parent
PRODUCTS_FOLDER = REPO_ROOT / "gumroad-templates"
KNOWN_JSON = REPO_ROOT / "data" / "gumroad-products.json"
README_PATH = REPO_ROOT / "README.md"

START_MARK = "<!-- GUMROAD:START -->"
END_MARK = "<!-- GUMROAD:END -->"

SECTIONS_REFERENCE = [
    "Business, CRM & Content Planners",
    "Finance & Budget Trackers",
    "Notion Life & Productivity OS",
    "AI & Automation Systems",
    "Desktop Applications (Windows Software Suite)",
]


def fetch_products():
    if not GUMROAD_ACCESS_TOKEN:
        raise RuntimeError("Missing GUMROAD_ACCESS_TOKEN repository secret")

    url = "https://api.gumroad.com/v2/products"
    resp = requests.get(
        url,
        headers={"Authorization": f"Bearer {GUMROAD_ACCESS_TOKEN}"},
        timeout=30,
    )
    resp.raise_for_status()
    data = resp.json()
    if not data.get("success"):
        raise RuntimeError(f"Gumroad API error: {data}")
    return data.get("products", [])


def load_known():
    if KNOWN_JSON.exists():
        return json.loads(KNOWN_JSON.read_text(encoding="utf-8"))
    return []


def save_known(products):
    KNOWN_JSON.parent.mkdir(parents=True, exist_ok=True)
    KNOWN_JSON.write_text(
        json.dumps(products, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def slugify(name: str) -> str:
    keep = "".join(c if c.isalnum() or c in " -_" else "" for c in name)
    return "-".join(keep.lower().split())[:60] or "product"


def create_product_page(product: dict):
    """ينشئ صفحة Markdown بنفس أسلوب الصفحات الموجودة (تحتوي رابط المتجر)."""
    PRODUCTS_FOLDER.mkdir(parents=True, exist_ok=True)
    slug = slugify(product.get("name", "product"))
    path = PRODUCTS_FOLDER / f"{slug}.md"
    if path.exists():
        return False

    name = product.get("name", "منتج بدون اسم")
    url = product.get("short_url") or product.get("url", "")
    price = product.get("formatted_price", "")
    description = product.get("description", "").strip()

    content = f"""# {name}

> **تصنيف:** Uncategorized — يحتاج تصنيف يدوي إلى أحد الأقسام الخمسة:
> {", ".join(SECTIONS_REFERENCE)}

**السعر:** {price}

{description}

[شراء من Gumroad]({url})
"""
    path.write_text(content, encoding="utf-8")
    return True


def render_readme_table(products):
    lines = ["| المنتج | السعر | التصنيف | رابط |", "|---|---|---|---|"]
    for p in products:
        name = p.get("name", "")
        price = p.get("formatted_price", "")
        url = p.get("short_url") or p.get("url", "")
        lines.append(f"| {name} | {price} | Uncategorized | [رابط الشراء]({url}) |")
    note = (
        "\n\n> ⚠️ المنتجات أعلاه غير مصنّفة بعد. صنّفها يدويًا هنا وفي أقسام "
        "Gumroad (Sections) إلى: " + "، ".join(SECTIONS_REFERENCE) + "\n"
    )
    return "\n".join(lines) + note


def update_readme(products):
    if not README_PATH.exists():
        print("README.md غير موجود - تخطّي التحديث.")
        return False

    content = README_PATH.read_text(encoding="utf-8")
    if START_MARK not in content or END_MARK not in content:
        print(f"⚠️ لم أجد العلامتين {START_MARK} / {END_MARK} في README.md")
        print(
            "أضف هذا القسم يدويًا مرة واحدة في المكان الذي تريد ظهوره فيه:\n"
            f"## 🖥️ 4. Desktop Applications (Windows Software Suite)\n"
            f"{START_MARK}\n{END_MARK}"
        )
        return False

    import re

    new_section = f"{START_MARK}\n{render_readme_table(products)}\n{END_MARK}"
    updated = re.sub(
        re.escape(START_MARK) + r".*?" + re.escape(END_MARK),
        new_section,
        content,
        flags=re.S,
    )

    if updated != content:
        README_PATH.write_text(updated, encoding="utf-8")
        return True
    return False


def main():
    products = fetch_products()
    if not products:
        print("لا توجد منتجات على Gumroad حاليًا.")
        sys.exit(0)

    known = load_known()
    known_ids = {p["id"] for p in known}
    new_products = [p for p in products if p.get("id") not in known_ids]

    created_any = False
    for p in new_products:
        if create_product_page(p):
            created_any = True
            print(f"تم إنشاء صفحة لمنتج جديد: {p.get('name')}")

    readme_changed = update_readme(products)

    if new_products or readme_changed or created_any:
        save_known(products)
        print(f"تم العثور على {len(new_products)} منتج/منتجات جديدة من Gumroad.")
        print("CHANGED=true")
    else:
        print("لا توجد تغييرات.")
        print("CHANGED=false")


if __name__ == "__main__":
    main()
