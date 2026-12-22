# Divar Sadra Apartment Market Tracker

ردیابی روزانه بازار فروش آپارتمان در شهر صدرا (فارس) از سایت دیوار.

## ساختار پروژه

```
divar-sadra-apartment-tracker/
├── data/
│   ├── raw/           # JSON خام هر روز
│   ├── processed/     # CSV و JSON تمیز
│   └── archive/
├── outputs/
│   ├── figures/       # نمودارها
│   └── reports/       # گزارش Markdown روزانه
├── reports/metrics/   # خلاصه آماری
├── scripts/
│   ├── process_data.py
│   ├── generate_charts.py
│   ├── generate_report.py
│   └── run_daily.py
├── src/divar_sadra/   # کتابخانه داخلی
└── .github/workflows/ # GitHub Action روزانه
```

## نصب (محلی)

```bash
cd divar-sadra-apartment-tracker
python -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

## اجرا با داده موجود

اگر یک فایل capture (مثل `divar_sadra_capture.json`) داری:

```bash
# کپی فایل خام به data/raw و اجرای کامل پایپ‌لاین
python scripts/run_daily.py --from-capture /path/to/divar_sadra_capture.json
```

یا مرحله‌به‌مرحله:

```bash
python scripts/process_data.py data/raw/capture_2026-12-06.json
python scripts/generate_charts.py --latest
python scripts/generate_report.py --latest
```

خروجی‌ها در:
- `data/processed/`
- `outputs/figures/`
- `outputs/reports/`
- `reports/metrics/`

## GitHub Actions

فایل `.github/workflows/daily_scrape.yml` هر روز ساعت ۰۴:۰۰ UTC اجرا می‌شود.  
فعلاً فقط داده‌های موجود در `data/raw/` را پردازش می‌کند.  
بعداً می‌توان اسکریپت live scrape را فعال کرد.

## وضعیت فعلی

- ✅ پارس لیست آگهی‌ها (عنوان، قیمت، محله، نردبان)
- ✅ آمار توصیفی + نمودار
- ✅ گزارش Markdown روزانه
- ⏳ استخراج جزئیات کامل (متراژ، خواب، سال ساخت) از صفحه تکی آگهی
- ⏳ اسکرپر زنده روزانه

## نویسنده

پروژه شخصی برای رصد بازار مسکن صدرا.
