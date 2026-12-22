"""Extract clean tabular and ML-ready features from Divar listings."""

from __future__ import annotations

import re
from typing import Any

NEIGHBORHOODS: list[str] = [
    "مولانا", "دانش", "البرز", "مطهرنیا", "بوستان", "دهخدا", "فردوسی",
    "اندیشه", "ملاصدرا", "زاگرس", "پاسارگاد", "پاسداران", "دستغیب",
    "ایران", "حافظ", "دنا", "امام خمینی", "خاتم الانبیا", "ارگ",
    "سروقامتان", "طلاییه", "مهرباران", "دوستی", "وزارت دفاع", "بناسازان",
    "وحدت بتن", "غدیر", "کوهرنگ", "اپادانا", "آپادانا", "بانک ملی",
    "آسمان صدرا", "مهر امام رضا", "مهر نگین", "مهرگان", "مهررضا",
    "دلگشا", "دراک", "سهند", "قائم",
]


def normalize_digits(text: str | None) -> str:
    """Convert Persian and Arabic digits to ASCII digits."""
    if not text:
        return ""
    persian = "۰۱۲۳۴۵۶۷۸۹"
    arabic = "٠١٢٣٤٥٦٧٨٩"
    out = str(text)
    for i in range(10):
        out = out.replace(persian[i], str(i)).replace(arabic[i], str(i))
    return out


def normalize_text(text: str | None) -> str:
    """Digits -> ASCII, ZWNJ -> space, Arabic ي/ك -> Persian ی/ک, collapse spaces."""
    out = normalize_digits(text)
    out = out.replace("\u200c", " ").replace("\u200f", " ").replace("ي", "ی").replace("ك", "ک")
    return re.sub(r"\s+", " ", out).strip()


_NOT_LETTER = r"(?![\u0600-\u06FF])"
_BED = r"(?:خواب|حواب|خ" + _NOT_LETTER + r")"


def extract_bedrooms(title: str) -> int | None:
    for n, words in ((4, r"(?:(?<!\d)4|چهار)"), (3, r"(?:(?<!\d)3|سه)"), (2, r"(?:(?<!\d)2|دو)"), (1, r"(?:(?<!\d)1|یک|تک)")):
        if re.search(words + r"\s*" + _BED, title):
            return n
    return None


def extract_features(listing: dict[str, Any]) -> dict[str, Any]:
    """Enrich a single listing dictionary with structured & binary ML features."""
    title = normalize_text(listing.get("title"))
    district = normalize_text(listing.get("district"))
    price = listing.get("price")

    # 1. فاز (Phase)
    phase: int | None = None
    if re.search(r"فاز\s*(?:2|دو)", title):
        phase = 2
    elif re.search(r"فاز\s*(?:1|یک)", title):
        phase = 1
    elif "فاز 2" in district:
        phase = 2
    elif "فاز 1" in district:
        phase = 1

    # 2. محله / بلوار / مجتمع
    found_areas: list[str] = []
    for name in NEIGHBORHOODS:
        if name in title:
            clean_name = "آپادانا" if name == "اپادانا" else name
            if clean_name not in found_areas:
                found_areas.append(clean_name)
    neighborhood = ", ".join(found_areas) if found_areas else None

    # 3. متراژ تراس و متراژ اصلی
    terrace_match = re.search(r"\+\s*(\d{1,3})\s*متر(?:ی)?\s*تراس", title)
    # None = not mentioned in the title (unknown), NOT "has no terrace"
    terrace_sqm = int(terrace_match.group(1)) if terrace_match else None

    title_no_terrace = re.sub(r"\+\s*\d+\s*متر(?:ی)?\s*تراس", "", title)
    area_match = re.search(
        r"(?:متراژ\s*)?(\d{2,3})\s*(?:متری|متر|م(?=\d|\s|$))", title_no_terrace
    )
    area_sqm: int | None = None
    if area_match:
        val = int(area_match.group(1))
        if 40 <= val <= 400:
            area_sqm = val

    # 4. تعداد خواب
    bedrooms = extract_bedrooms(title)

    # 5. طبقه
    floor: int | None = None
    for idx, word in enumerate(["اول", "دوم", "سوم", "چهارم"], start=1):
        if f"طبقه {word}" in title or f"طبقه {idx}" in title:
            floor = idx
            break

    # 6. وضعیت نوسازی / سال ساخت تقریبی
    is_newly_built = int(
        any(k in title for k in ["نوساز", "صفر", "کلید نخورده", "کیلید نخورده"])
    )
    is_renovated = int("بازسازی" in title)
    construction_status = (
        "نوساز / کلید نخورده"
        if is_newly_built
        else ("بازسازی شده" if is_renovated else None)
    )

    # 7. قیمت به ازای هر متر (میلیون تومان)
    price_per_sqm_million = (
        round((price / area_sqm) / 1e6, 2)
        if price and area_sqm and area_sqm > 0
        else None
    )

    enriched = dict(listing)
    enriched.update(
        {
            "phase": phase,
            "neighborhood_or_complex": neighborhood,
            "area_sqm": area_sqm,
            "terrace_sqm": terrace_sqm,
            "bedrooms": bedrooms,
            "floor": floor,
            "construction_status": construction_status,
            "price_per_sqm_million": price_per_sqm_million,
            "is_newly_built": is_newly_built,
            "is_renovated": is_renovated,
            "is_shakhsi_saz": int("شخصی ساز" in title or "شخصی‌ساز" in title),
            "is_maskan_mehr": int("مسکن مهر" in title or "صدرامهر" in title),
            "is_villaei": int("ویلایی" in title),
            "has_sanad": int(
                any(k in title for k in ["سند", "ملکی", "تک برگ", "تکبرگ"])
            ),
            "is_luxury": int(any(k in title for k in ["لوکس", "فوق لوکس"])),
            "is_takmil": int(
                any(k in title for k in ["تکمیل", "فول فرنیش", "فول امکانات"])
            ),
            "is_kham": int("خام" in title),
            "is_kam_vahed": int(
                any(
                    k in title
                    for k in [
                        "کم واحد", "تکواحدی", "تک واحدی",
                        "6واحدی", "6 واحدی", "12واحدی", "دوازده واحدی",
                    ]
                )
            ),
            "has_view": int("ویو" in title or "ویودار" in title),
            "is_southern": int("جنوبی" in title),
            "is_furnished": int("فرنیش" in title),
            "has_terrace": int(bool(terrace_sqm)),
            "area_missing": int(area_sqm is None),
            "bedrooms_missing": int(bedrooms is None),
            "is_non_apartment_ad": int(
                any(k in title for k in ["امتیاز", "خریدار", "پکیج"])
            ),
        }
    )
    return enriched


def enrich_listings(listings: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Enrich all listings in a list."""
    return [extract_features(item) for item in listings]