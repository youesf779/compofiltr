# 🍌 NanaBanana Image Generator API

API احترافية لتوليد الصور بالذكاء الاصطناعي — مجانية على Railway.app

---

## 📁 هيكل المشروع (4 ملفات فقط)

```
nanobanana-api/
├── app.py            ← السيرفر الرئيسي (Flask) — الروابط هنا
├── core.py           ← نفس الكود الأصلي 100% بدون تغيير
├── requirements.txt  ← المكتبات
├── Procfile          ← تشغيل السيرفر على Railway
├── .gitignore
└── README.md
```

---

## 🚀 خطوات الرفع والنشر — بالترتيب

### ① رفع على GitHub

1. اذهب لـ [github.com](https://github.com) وسجّل دخول
2. اضغط **"New repository"** (زر الـ + في الأعلى)
3. اسم الـ repo: `nanobanana-api`
4. اختر **Public** ← اضغط **Create repository**
5. افتح **Terminal** (أو CMD على Windows) في مجلد الملفات وشغّل:

```bash
git init
git add .
git commit -m "🍌 NanaBanana API v1.0"
git branch -M main
git remote add origin https://github.com/YOUR_USERNAME/nanobanana-api.git
git push -u origin main
```

> استبدل `YOUR_USERNAME` باسم مستخدمك على GitHub

---

### ② نشر على Railway.app (مجاني — بدون حد للوقت)

1. اذهب لـ **[railway.app](https://railway.app)**
2. اضغط **"Start a New Project"**
3. اختر **"Deploy from GitHub repo"**
4. اختر **nanobanana-api** من القائمة
5. Railway هيكتشف الـ Procfile تلقائياً ويبدأ النشر
6. بعد 1-2 دقيقة → اضغط على المشروع → **Settings** → **Domains**
7. اضغط **"Generate Domain"** — هتحصل على رابطك مثل:

```
https://nanobanana-api-production.up.railway.app
```

**خلاص! الـ API شغال 24/7 مجاناً** ✅

---

## 📖 الاستخدام

### توليد صورة من نص
```
GET /api/text-to-image

المعاملات الإجبارية:
  proxy  = user:pass@host:port
  prompt = وصف الصورة

المعاملات الاختيارية:
  resolution   = 1K | 2K | 4K              (افتراضي: 2K)
  aspect_ratio = Auto|1:1|9:16|16:9|3:4    (افتراضي: Auto)
  format       = png | jpg | webp           (افتراضي: png)
```

**مثال:**
```
https://nanobanana-api-production.up.railway.app/api/text-to-image?proxy=myuser:mypass@1.2.3.4:8080&prompt=beautiful cat&resolution=4K&aspect_ratio=16:9
```

---

### تعديل صورة موجودة
```
GET /api/image-to-image

المعاملات الإجبارية:
  proxy     = user:pass@host:port
  prompt    = وصف التعديل
  image_url = https://رابط-الصورة-الأصلية

المعاملات الاختيارية: (نفس أعلاه)
```

**مثال:**
```
https://nanobanana-api-production.up.railway.app/api/image-to-image?proxy=myuser:mypass@1.2.3.4:8080&prompt=add snow&image_url=https://example.com/photo.jpg&resolution=2K
```

---

## 📨 شكل الاستجابة

### نجاح ✅
```json
{
  "success": true,
  "image_url": "https://file.nanobanana.org/outputs/abc123.png",
  "task_id": "abc123",
  "mode": "text-to-image",
  "settings": {
    "resolution": "2K",
    "aspect_ratio": "Auto",
    "format": "png"
  },
  "prompt": "beautiful cat"
}
```

### خطأ ❌
```json
{
  "success": false,
  "error": "❌ معامل 'proxy' مطلوب ولا يمكن تخطيه",
  "hint": "أضف ?proxy=user:pass@host:port"
}
```

---

## 🌐 صيغ البروكسي المدعومة

```
# الصيغة المفضلة:
user:pass@host:port
myuser:mypass@1.2.3.4:8080

# الصيغة الأصلية:
host:port:user:pass
1.2.3.4:8080:myuser:mypass

# مثال Bright Data:
brd-customer-xxx:password@brd.superproxy.io:33335
```

---

## ⏱️ ملاحظات

- **وقت الاستجابة:** 2-5 دقائق (طبيعي — تسجيل دخول + OTP + توليد)
- **Railway مجاني:** 5 دولار رصيد مجاني كل شهر ← يكفي لوقت طويل
- **البروكسي إجباري:** بدونه الطلب يُرفض فوراً

---

*🍌 NanaBanana API — Built with Flask on Railway*
