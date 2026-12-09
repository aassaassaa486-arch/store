# ركن الفرح — متجر قرطاسية وألعاب وهدايا

متجر إلكتروني عربي (RTL) مبني بـ **Python + Flask + SQLite**، مع سلة مشتريات، وإتمام الطلب (الدفع عند الاستلام)، ولوحة إدارة للمنتجات والطلبات.

## المزايا

- ثلاثة أقسام: قرطاسية، ألعاب، هدايا + بحث
- سلة مشتريات مع التحقق من المخزون
- إتمام الطلب وحفظه في قاعدة البيانات وخصم الكمية تلقائياً
- لوحة إدارة: إضافة/تعديل/حذف المنتجات، ومتابعة الطلبات وتغيير حالتها
- واجهة متجاوبة مع الموبايل
- أمان: حماية CSRF، جلسات HttpOnly/SameSite، تحديد محاولات دخول الإدارة، ترويسات أمان (CSP وغيرها)
- اختبارات آلية + Docker + GitHub Actions

## التشغيل محلياً

```bash
python -m venv .venv
source .venv/bin/activate        # على ويندوز: .venv\Scripts\activate
pip install -r requirements.txt
python app.py
```

افتح http://localhost:5000

لوحة الإدارة: http://localhost:5000/admin/login
(كلمة المرور الافتراضية للتطوير `admin123`، غيّرها عبر `ADMIN_PASSWORD`.)

## الإعدادات (متغيرات البيئة)

| المتغير | الوصف |
|---|---|
| `APP_ENV` | ضعها `production` في الإنتاج (تفرض تغيير المفتاح وكلمة المرور) |
| `SECRET_KEY` | مفتاح الجلسات، قيمة عشوائية طويلة |
| `ADMIN_PASSWORD` | كلمة مرور لوحة الإدارة |
| `STORE_NAME` / `STORE_PHONE` | اسم المتجر ورقم الهاتف |
| `DB_PATH` | مسار ملف قاعدة البيانات |
| `PORT` | المنفذ (الافتراضي 5000) |

انظر `.env.example`.

## الاختبارات

```bash
python -m unittest discover -s tests -v
```

## Docker

```bash
docker build -t store .
docker run -p 5000:5000 -v store-data:/data \
  -e APP_ENV=production -e SECRET_KEY=... -e ADMIN_PASSWORD=... store
```

## رفعه على GitHub

```bash
git init
git add .
git commit -m "Initial commit: stationery, toys and gifts store"
git branch -M main
git remote add origin https://github.com/USERNAME/REPO.git
git push -u origin main
```

> ملاحظة: GitHub Pages يستضيف مواقع ثابتة فقط ولا يشغّل Flask. لنشر المتجر على الإنترنت استخدم خدمة استضافة Python مثل Render أو Railway أو PythonAnywhere، أو خادم VPS مع Docker.

## هيكل المشروع

```
app.py              التطبيق (المسارات وقاعدة البيانات والأمان)
templates/          قوالب HTML
static/style.css    التنسيق
tests/              الاختبارات
Dockerfile          صورة الإنتاج
.github/workflows/  CI
```

## تطوير لاحق مقترح

- رفع صور المنتجات بدل الروابط
- بوابة دفع إلكتروني
- حسابات للزبائن وسجل الطلبات
- إشعار تلقائي (تلكرام/واتساب) عند وصول طلب جديد
