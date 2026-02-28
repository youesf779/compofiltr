#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
NanaBanana API — Core Logic
يدعم رفع حتى 8 صور في image-to-image
"""

import re
import time
import random
import string
import requests

BASE_URL    = "https://nanobanana.org"
MAILTM_URL  = "https://api.mail.tm"

BASE_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/145.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "ar,en-US;q=0.9,en;q=0.8",
    "Origin":  BASE_URL,
    "Referer": BASE_URL + "/",
}

_IMAGE_KEYS = [
    "image_url", "imageUrl", "image", "img_url", "output_url",
    "outputUrl", "file_url", "fileUrl", "url", "output", "result", "src",
]

MAX_IMAGES = 8  # الحد الأقصى للصور


# ─────────────────────────────────────────────
#  Parse Proxy
# ─────────────────────────────────────────────

def parse_proxy_string(proxy_str: str) -> dict:
    """
    يقبل صيغتين:
      user:pass@host:port   ← مفضل
      host:port:user:pass   ← الأصلية
    """
    proxy_str = proxy_str.strip()

    if "@" in proxy_str:
        credentials, hostport = proxy_str.rsplit("@", 1)
        if ":" in credentials and ":" in hostport:
            url = f"http://{credentials}@{hostport}"
            return {"http": url, "https": url}
        raise ValueError(f"صيغة proxy خاطئة: {proxy_str}")

    parts = proxy_str.split(":")
    if len(parts) == 4:
        host, port, user, password = parts
        url = f"http://{user}:{password}@{host}:{port}"
        return {"http": url, "https": url}

    raise ValueError(
        f"صيغة proxy غير مدعومة: {proxy_str!r}\n"
        "الصيغ المقبولة:\n"
        "  user:pass@host:port\n"
        "  host:port:user:pass"
    )


# ─────────────────────────────────────────────
#  Step 1: Temp Email
# ─────────────────────────────────────────────

def create_email(proxies: dict) -> tuple:
    domains_resp = requests.get(
        f"{MAILTM_URL}/domains", timeout=15, proxies=proxies
    )
    domains_resp.raise_for_status()
    domain = domains_resp.json()["hydra:member"][0]["domain"]

    user     = "".join(random.choices(string.ascii_lowercase + string.digits, k=10))
    address  = f"{user}@{domain}"
    password = "".join(random.choices(string.ascii_letters + string.digits, k=16))

    requests.post(
        f"{MAILTM_URL}/accounts",
        json={"address": address, "password": password},
        timeout=15, proxies=proxies,
    )

    token_resp = requests.post(
        f"{MAILTM_URL}/token",
        json={"address": address, "password": password},
        timeout=15, proxies=proxies,
    ).json()

    if "token" not in token_resp:
        raise RuntimeError(f"فشل JWT: {token_resp}")

    return address, password, token_resp["token"]


# ─────────────────────────────────────────────
#  Steps 2-5: OTP Login
# ─────────────────────────────────────────────

def login(address: str, mail_jwt: str, proxies: dict) -> requests.Session:
    session = requests.Session()
    session.headers.update(BASE_HEADERS)
    session.proxies.update(proxies)

    # CSRF
    csrf_resp = session.get(f"{BASE_URL}/api/auth/csrf", timeout=15)
    csrf_data = csrf_resp.json()
    if "csrfToken" not in csrf_data:
        raise RuntimeError(f"فشل CSRF: {csrf_data}")
    csrf = csrf_data["csrfToken"]

    # طلب OTP
    session.post(
        f"{BASE_URL}/api/auth/send-code",
        json={"email": address},
        headers={**BASE_HEADERS, "Content-Type": "application/json"},
        timeout=15,
    )

    # قراءة OTP
    mail_headers = {"Authorization": f"Bearer {mail_jwt}"}
    otp      = None
    deadline = time.time() + 90

    while time.time() < deadline:
        try:
            msgs = requests.get(
                f"{MAILTM_URL}/messages",
                headers=mail_headers, timeout=15, proxies=proxies,
            ).json()
        except Exception:
            time.sleep(5)
            continue

        for msg in msgs.get("hydra:member", []):
            body = requests.get(
                f"{MAILTM_URL}/messages/{msg['id']}",
                headers=mail_headers, timeout=15, proxies=proxies,
            ).json()
            html = body.get("html", "")
            if isinstance(html, list):
                html = " ".join(html)
            full_text = body.get("text", "") + " " + html
            m = re.search(r"\b(\d{5,6})\b", full_text)
            if m:
                otp = m.group(1)
                break

        if otp:
            break
        time.sleep(5)

    if not otp:
        raise TimeoutError("❌ لم يصل OTP خلال 90 ثانية")

    # التحقق
    verify_resp = session.post(
        f"{BASE_URL}/api/auth/callback/email-code",
        data={
            "email":       address,
            "code":        otp,
            "redirect":    "false",
            "csrfToken":   csrf,
            "callbackUrl": BASE_URL + "/",
        },
        headers={
            **BASE_HEADERS,
            "Content-Type":          "application/x-www-form-urlencoded",
            "x-auth-return-redirect": "1",
        },
        timeout=20,
    )

    if verify_resp.status_code not in (200, 302):
        raise RuntimeError(
            f"فشل التحقق: HTTP {verify_resp.status_code}\n{verify_resp.text[:300]}"
        )

    return session


# ─────────────────────────────────────────────
#  Step 6: Upload Image Functions
# ─────────────────────────────────────────────

def upload_image(session: requests.Session, image_url: str, proxies: dict) -> str:
    """رفع صورة من URL وإرجاع الرابط العام"""
    img_bytes = requests.get(image_url, timeout=30, proxies=proxies).content

    ext_map = {".png": "image/png", ".webp": "image/webp", ".gif": "image/gif"}
    ctype   = "image/jpeg"
    for ext, ct in ext_map.items():
        if image_url.lower().endswith(ext):
            ctype = ct
            break

    return _upload_bytes(session, img_bytes, ctype)


def upload_image_bytes(
    session:      requests.Session,
    img_bytes:    bytes,
    content_type: str,
) -> str:
    """رفع صورة من bytes مباشرة (للملفات المرفوعة عبر POST multipart)"""
    ctype = content_type.split(";")[0].strip() or "image/jpeg"
    return _upload_bytes(session, img_bytes, ctype)


def _upload_bytes(session: requests.Session, img_bytes: bytes, ctype: str) -> str:
    """الدالة المشتركة لرفع الـ bytes على خادم NanaBanana"""
    ext = ctype.split("/")[1].split(";")[0]

    presign_resp = session.get(
        f"{BASE_URL}/api/upload",
        params={
            "filename":    f"upload.{ext}",
            "contentType": ctype,
            "fileSize":    len(img_bytes),
            "pathPrefix":  "uploads",
        },
        headers=BASE_HEADERS, timeout=15,
    )
    data = presign_resp.json()

    upload_url = (
        data.get("uploadUrl") or data.get("signedUrl")
        or data.get("url")    or data.get("presignedUrl")
    )
    public_url = data.get("publicUrl") or data.get("fileUrl") or data.get("cdnUrl")

    if not upload_url:
        raise RuntimeError(f"لم يُعثر على Presigned URL في: {data}")

    put_resp = requests.put(
        upload_url,
        data=img_bytes,
        headers={"Content-Type": ctype, "Origin": BASE_URL, "Referer": BASE_URL + "/"},
        timeout=60,
    )
    if put_resp.status_code not in (200, 204):
        raise RuntimeError(f"فشل رفع الصورة: HTTP {put_resp.status_code}")

    if public_url and public_url.startswith("http"):
        return public_url

    m = re.search(r"/(uploads/[^?]+)", upload_url)
    if m:
        return f"https://file.nanobanana.org/{m.group(1)}"

    raise RuntimeError("لم يُعثر على الرابط العام بعد الرفع")


# ─────────────────────────────────────────────
#  Submit Generation
# ─────────────────────────────────────────────

def submit(
    session:       requests.Session,
    prompt:        str,
    resolution:    str  = "2K",
    aspect_ratio:  str  = "Auto",
    output_format: str  = "png",
    image_urls:    list = None,
) -> str:
    gen_type = "image-to-image" if image_urls else "text-to-image"

    payload = {
        "model":         "nano-banana-pro",
        "type":          gen_type,
        "prompt":        prompt,
        "resolution":    resolution,
        "output_format": output_format,
    }
    if aspect_ratio and aspect_ratio.lower() != "auto":
        payload["aspect_ratio"] = aspect_ratio
    if image_urls:
        payload["image_input"] = image_urls

    resp = session.post(
        f"{BASE_URL}/api/nano-banana/kie/submit",
        json=payload,
        headers={**BASE_HEADERS, "Content-Type": "application/json"},
        timeout=30,
    )

    if resp.status_code == 402:
        raise RuntimeError("❌ رصيد غير كافٍ (402)")
    if resp.status_code == 401:
        raise RuntimeError("❌ Session انتهت (401)")
    if resp.status_code == 429:
        raise RuntimeError("❌ تجاوزت الحد (429)")
    if resp.status_code not in (200, 201, 202):
        raise RuntimeError(f"❌ HTTP {resp.status_code}: {resp.text[:300]}")

    data    = resp.json()
    task_id = _extract_task_id(data)
    if not task_id:
        raise RuntimeError(f"لم يُعثر على task_id في: {data}")
    return str(task_id)


def _extract_task_id(data) -> str | None:
    for k in ("id", "task_id", "taskId", "job_id", "request_id"):
        v = data.get(k) if isinstance(data, dict) else None
        if v:
            return str(v)
    if isinstance(data, dict):
        for k in ("data", "result", "output", "task", "job"):
            nested = data.get(k)
            if isinstance(nested, dict):
                for nk in ("id", "task_id", "taskId"):
                    if nested.get(nk):
                        return str(nested[nk])
            elif isinstance(nested, (str, int)) and nested:
                return str(nested)
    if isinstance(data, (str, int)):
        return str(data)
    return None


# ─────────────────────────────────────────────
#  Polling
# ─────────────────────────────────────────────

def find_image_url(obj, depth: int = 0) -> str | None:
    if depth > 5:
        return None
    if isinstance(obj, str):
        if re.search(r'\.(png|jpg|jpeg|webp)(\?|$)', obj, re.I):
            return obj
        if "r2.cloudflarestorage" in obj or "file.nanobanana" in obj:
            return obj
        return None
    if isinstance(obj, dict):
        for k in _IMAGE_KEYS:
            v = obj.get(k)
            if v and isinstance(v, str) and v.startswith("http"):
                found = find_image_url(v, depth + 1)
                if found:
                    return found
        for v in obj.values():
            found = find_image_url(v, depth + 1)
            if found:
                return found
    if isinstance(obj, list):
        for item in obj:
            found = find_image_url(item, depth + 1)
            if found:
                return found
    return None


def poll(session: requests.Session, task_id: str, timeout: int = 270) -> str:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            resp = session.get(
                f"{BASE_URL}/api/nano-banana/status/{task_id}",
                headers=BASE_HEADERS, timeout=15,
            )
            data = resp.json()
        except Exception:
            time.sleep(6)
            continue

        img = find_image_url(data)
        if img:
            return img

        status = (data.get("status") or data.get("state") or "").lower()
        if status in ("failed", "error", "cancelled"):
            raise RuntimeError(f"❌ فشل التوليد: {status} | {data}")

        time.sleep(6)

    raise TimeoutError(f"❌ انتهت مهلة الانتظار ({timeout}s)")


# ─────────────────────────────────────────────
#  Main Generate — entry point
# ─────────────────────────────────────────────

def generate(
    prompt:                str,
    proxy_str:             str,
    resolution:            str  = "2K",
    aspect_ratio:          str  = "Auto",
    output_format:         str  = "png",
    # ← للتوافق مع الإصدار القديم (صورة واحدة بـ URL)
    reference_image_url:   str  = None,
    # ← الجديد: قائمة URLs (حتى 8 صور)
    reference_image_urls:  list = None,
    # ← الجديد: ملفات مرفوعة مباشرة — قائمة من (bytes, content_type)
    reference_image_files: list = None,
) -> dict:
    proxies = parse_proxy_string(proxy_str)

    address, _, mail_jwt = create_email(proxies)
    session              = login(address, mail_jwt, proxies)

    # ─── تجميع كل الصور وترتيب الأولويات ───
    all_uploaded_urls = []

    # 1. صورة واحدة بـ URL (الطريقة القديمة)
    if reference_image_url and reference_image_url.strip():
        url = upload_image(session, reference_image_url.strip(), proxies)
        all_uploaded_urls.append(url)

    # 2. قائمة URLs متعددة
    if reference_image_urls:
        for img_url in reference_image_urls[:MAX_IMAGES]:
            if img_url and img_url.strip():
                url = upload_image(session, img_url.strip(), proxies)
                all_uploaded_urls.append(url)
                if len(all_uploaded_urls) >= MAX_IMAGES:
                    break

    # 3. ملفات bytes مرفوعة مباشرة
    if reference_image_files:
        remaining = MAX_IMAGES - len(all_uploaded_urls)
        for img_bytes, ctype in reference_image_files[:remaining]:
            url = upload_image_bytes(session, img_bytes, ctype)
            all_uploaded_urls.append(url)

    # قصر النهائي على MAX_IMAGES
    image_urls = all_uploaded_urls[:MAX_IMAGES] if all_uploaded_urls else None

    task_id = submit(session, prompt, resolution, aspect_ratio, output_format, image_urls)
    img_url = poll(session, task_id)

    return {
        "success":     True,
        "image_url":   img_url,
        "task_id":     task_id,
        "mode":        "image-to-image" if image_urls else "text-to-image",
        "images_used": len(image_urls) if image_urls else 0,
        "settings": {
            "resolution":   resolution,
            "aspect_ratio": aspect_ratio,
            "format":       output_format,
        },
        "prompt": prompt,
    }
