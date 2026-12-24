# ساخت آوا از سورس

## پیش‌نیازها

- Windows 10/11 64-bit
- Python 3.11 64-bit (نسخه‌های ۳٫۱۰ و ۳٫۱۲ также محتمل‌اند اما تست‌ها روی ۳٫۱۱٫۹ انجام شده‌اند)
- Inno Setup 6 (فقط برای ساخت فایل Setup؛ برای ساخت `AAVA.exe` لازم نیست)
- اتصال اینترنت برای نصب بسته‌ها
- برای بسته‌بندی با پشتیبانی GPU: بسته‌های `nvidia-cublas-cu12`، `nvidia-cudnn-cu12` و `nvidia-cuda-nvrtc-cu12` (در `requirements-dev.txt` هستند)

## ۱. محیط مجازی و وابستگی‌ها

از ریشه مخزن در PowerShell:

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip wheel setuptools
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
```

- `requirements.txt`: وابستگی‌های اصلی زمان اجرا (PySide6 Essentials، faster-whisper، sounddevice، numpy، soxr، psutil)
- `requirements-gpu.txt`: کتابخانه‌های اجرایی CUDA/cuDNN (حدود ۱٫۶ گیگابایت دانلود)
- `requirements-dev.txt`: موارد بالا + pytest، pytest-qt، Pillow، PyInstaller، edge-tts (فقط برای بازتولید نمونه صوتی)

برای نصب فقط CPU (بدون GPU):

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

در این حالت PyInstaller هشدار می‌دهد پوشه‌های NVIDIA وجود ندارند و برنامه بدون DLLهای GPU ساخته می‌شود؛ آوا با CPU کار می‌کند.

## ۲. اجرای تست‌ها

```powershell
$env:PYTHONUTF8 = '1'
.\.venv\Scripts\python.exe -X utf8 -m pytest -q
```

- تست‌های UI با `QT_QPA_PLATFORM=offscreen` در `tests/conftest.py` اجرا می‌شوند و پنجره واقعی باز نمی‌کنند.
- تست‌های `integration` در صورت وجود مدل در `%LOCALAPPDATA%\AAVA\models\large-v3-turbo` (یا مسیر `AAVA_TEST_MODEL_DIR`) اجرا می‌شوند؛ در غیر این صورت خودکار skip می‌شوند.
- تست مقایسه گفتار سریع (`tests/test_fast_speech.py`) به‌صورت پیش‌فرض skip است و با `AAVA_TEST_FAST_SPEECH=1` و وجود مدل `large-v3` اجرا می‌شود. برای اجرای بدون رقابت با GPU مشغول: `AAVA_TEST_FAST_FORCE_CPU=1`.
- تست‌های `live` فقط با `AAVA_LIVE_TESTS=1` اجرا می‌شوند.
- مجموع تست‌ها در زمان تحویل نسخه ۱٫۳٫۰: **۳۱۰ تست** (شامل ۱ تست اختیاری گفتار سریع؛ جزئیات در `docs/TEST_RESULTS.md`).

### تست‌های زنده (دسکتاپ واقعی)

```powershell
# تایپ واقعی یونیکد در یک پردازه جدا (پنجره مقصد را موقتاً جلو می‌آورد)
.\.venv\Scripts\python.exe -X utf8 scripts\live_injection_check.py

# میکروفون واقعی (۲ ثانیه)
.\.venv\Scripts\python.exe -X utf8 scripts\live_mic_check.py 2

# کل زنجیره: کنترلر + مدل واقعی + کلیپ‌بورد + SendInput در پردازه جدا
.\.venv\Scripts\python.exe -X utf8 scripts\live_e2e_check.py
```

این اسکریپت‌ها پنجره را موقتاً به جلو می‌آورند و کلیپ‌بورد را تغییر می‌دهند؛ سپس کلیپ‌بورد قبلی را برمی‌گردانند. آن‌ها را زمانی اجرا کنید که بتوانید تمرکز صفحه‌کلید را برای چند ثانیه آزاد بگذارید.

## ۳. ساخت فایل اجرایی با PyInstaller

```powershell
.\.venv\Scripts\python.exe scripts\generate_icon.py
.\.venv\Scripts\python.exe -m PyInstaller --noconfirm --clean installer\aava.spec
```

خروجی: `dist\AAVA\AAVA.exe` و پوشه `dist\AAVA\_internal` (در مجموع حدود ۲٫۳ گیگابایت، شامل حدود ۱٫۹۵ گیگابایت کتابخانه‌های CUDA/cuDNN). این پوشه را جابه‌جا یا تقسیم نکنید؛ `AAVA.exe` و `_internal` باید کنار هم بمانند.

اگر Inno Setup نصب نیست، ساخت با شکست مواجه نمی‌شود؛ فقط مرحله نصب‌کننده رد می‌شود.

## ۴. ساخت نصب‌کننده با Inno Setup

Inno Setup 6 را نصب کنید (مثلاً با `winget install JRSoftware.InnoSetup` یا از `jrsoftware.org`). سپس:

```powershell
& "${env:LOCALAPPDATA}\Programs\Inno Setup 6\ISCC.exe" installer\AAVA.iss
```

یا کل مراحل (تست + آیکون + PyInstaller + Inno) را با یک دستور:

```powershell
powershell -ExecutionPolicy Bypass -File installer\build.ps1
# یا برای رد کردن تست‌ها/نصب‌کننده:
powershell -ExecutionPolicy Bypass -File installer\build.ps1 -SkipTests -SkipInstaller
```

خروجی نصب‌کننده: `installer\output\AAVA-Setup-1.3.0.exe`.

نصب‌کننده شامل مدل گفتار **نیست**. مدل در نخستین اجرا از Hugging Face دریافت می‌شود. فایل‌های `dist\`, `build\` و `installer\output\` در `.gitignore` هستند و در Git ثبت نمی‌شوند.

## ۵. بررسی ساخت

```powershell
# گزارش سلامت (بدون باز کردن پنجره)
Start-Process -FilePath .\dist\AAVA\AAVA.exe -ArgumentList '--self-check',"`"$env:TEMP\aava-self-check.json`"" -Wait
Get-Content "$env:TEMP\aava-self-check.json"

# اجرای مستقیم
.\dist\AAVA\AAVA.exe --version
.\dist\AAVA\AAVA.exe
```

برای تست بارگذاری مدل واقعی در نسخه frozen بدون دست‌زدن به داده‌های اصلی، می‌توانید یک پوشه داده موقت ساخت و پوشه `models` را با Junction به مدل‌های موجود وصل کرد:

```powershell
$d = "$env:TEMP\aava-frozen-check"
New-Item -ItemType Directory -Force $d | Out-Null
New-Item -ItemType Junction -Path "$d\models" -Target "$env:LOCALAPPDATA\AAVA\models"
@'
{"shortcut":"right_alt","activation_mode":"hold","microphone":null,"run_at_startup":false,"processing_mode":"auto","model":"large-v3","hotwords":"","settings_revision":2}
'@ | Set-Content -Path "$d\settings.json" -Encoding UTF8
.\dist\AAVA\AAVA.exe --data-dir $d --hidden
# چند ثانیه صبر کنید، سپس در $d\logs\aava.log رویداد whisper_model_ready با device=cuda را ببینید
```

پس از بررسی، پروسه `AAVA.exe` را از Task Manager ببندید و پوشه موقت را حذف کنید. (اگر PowerShell 5.1 فایل JSON را با BOM بنویسد، نسخه‌های جدید آوا آن را می‌خوانند.)

## ۶. ساختار خروجی‌ها

| مسیر | توضیح |
|---|---|
| `dist\AAVA\AAVA.exe` | اجرایی پنجره‌ای (بدون کنسول) |
| `dist\AAVA\_internal\` | مفسر Python، کتابخانه‌ها، PySide6، CUDA/cuDNN، قلم‌ها، آیکون‌ها |
| `installer\output\AAVA-Setup-1.3.0.exe` | نصب‌کننده ویندوز (تولیدشده) |
| `build\` | فایل‌های میانی PyInstaller (قابل حذف) |

## ۷. عیب‌یابی ساخت

- **خطای `nvidia` در PyInstaller:** مطمئن شوید `requirements-dev.txt` نصب شده و پوشه `.venv\Lib\site-packages\nvidia\cublas\bin` وجود دارد.
- **خطای Inno Setup / `ISCC.exe not found`:** مسیر Inno Setup 6 را بررسی کنید؛ اسکریپت `build.ps1` مسیرهای رایج از جمله `%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe` را می‌گردد.
- **کمبود فضا:** ساخت به حدود ۵ گیگابایت فضای آزاد نیاز دارد (پوشه `build` + `dist` + نصب‌کننده).
- **فونت فارسی در UI دیده نمی‌شود:** فایل‌های `aava\assets\fonts\Vazirmatn-*.ttf` باید در بسته باشند؛ اسکریپت spec کل پوشه `aava\assets` را کپی می‌کند.
- **نسخه PyInstaller:** روی 6.22.3 تست شده است؛ نسخه‌های قدیمی‌تر ممکن است با PySide6 6.12 سازگار نباشند.
