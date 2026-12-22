# راهنمای نصب آوا (AAVA)

## پیش‌نیازها

| مورد | حداقل | پیشنهادی |
|---|---|---|
| سیستم‌عامل | Windows 10 (64-bit) | Windows 11 (64-bit) |
| پردازنده | 4 هسته | Intel Core i5 نسل ۱۳ یا بهتر |
| حافظه RAM | ۸ گیگابایت | ۱۶ گیگابایت یا بیشتر |
| فضای دیسک | ۶ گیگابایت آزاد | ۱۰ گیگابایت آزاد (نصب ~۲٫۳ + مدل ۲٫۹ گیگابایت) |
| کارت گرافیک | لازم نیست؛ CPU پشتیبانی می‌شود | NVIDIA با درایور جدید (CUDA 12)؛ مثلاً RTX 4060 |
| میکروفون | هر میکروفون ورودی متصل یا داخلی | میکروفون با نویز کم |
| اینترنت | فقط برای دریافت اولیه مدل | اتصال پایدار |

- **Python لازم نیست.** نسخه نصب‌شده همه چیز را همراه دارد.
- **CUDA Toolkit لازم نیست.** کتابخانه‌های اجرایی CUDA 12 و cuDNN 9 همراه برنامه نصب می‌شوند. فقط درایور NVIDIA را به‌روز نگه دارید.
- نسخه‌های ۳۲ بیتی ویندوز پشتیبانی نمی‌شوند.

## روش ۱: نصب با فایل Setup (پیشنهادی)

1. فایل `AAVA-Setup-1.2.0.exe` را از پوشه `installer\output` (یا محل انتشار) اجرا کنید.
2. اگر ویندوز SmartScreen هشدار داد، چون فایل امضای تجاری ندارد، روی **More info** و سپس **Run anyway** بزنید.
3. در صفحه مقصد، مسیر پیش‌فرض `C:\Program Files\AAVA` را بپذیرید یا مسیر دیگری انتخاب کنید.
4. در صفحه وظایف:
   - **Create a desktop shortcut** (اختیاری): میان‌بر روی دسکتاپ.
   - **Start AAVA automatically when I sign in to Windows** (پیشنهادی): ثبت مقدار `AAVA` در `HKCU\Software\Microsoft\Windows\CurrentVersion\Run` با پارامتر `--hidden`. آوا در نخستین اجرا این مقدار را می‌خواند و گزینه «اجرای خودکار با شروع ویندوز» را در تنظیمات فعال نشان می‌دهد. این گزینه را می‌توانید بعداً از تنظیمات آوا هم روشن/خاموش کنید.
5. **Install** را بزنید. کپی فایل‌ها (حدود ۲٫۳ گیگابایت شامل کتابخانه‌های GPU) ممکن است یک تا چند دقیقه طول بکشد.
6. در پایان می‌توانید گزینه **Launch AAVA now** را نگه دارید و **Finish** را بزنید.

نصب بی‌صدا (برای استقرار سازمانی):

```powershell
Start-Process -FilePath .\AAVA-Setup-1.2.0.exe -ArgumentList '/VERYSILENT','/SUPPRESSMSGBOXES','/NORESTART' -Wait
```

نصب‌کننده به‌طور پیش‌فرض به دسترسی مدیر نیاز دارد. برای نصب در مسیر دلخواه: `/DIR="D:\Apps\AAVA"`. برای نصب بدون دسترسی مدیر (فقط برای کاربر جاری، در `%LOCALAPPDATA%\Programs\AAVA`) می‌توانید از سوییچ `/CURRENTUSER` استفاده کنید:

```powershell
Start-Process -FilePath .\AAVA-Setup-1.2.0.exe -ArgumentList '/CURRENTUSER','/VERYSILENT','/SUPPRESSMSGBOXES','/NORESTART' -Wait
```

## روش ۲: نسخه پرتابل

پوشه `dist\AAVA` را همراه با تمام محتویات آن (از جمله `_internal`) در جایی مثل `D:\Apps\AAVA` کپی کنید و `AAVA.exe` را اجرا کنید. نسخه پرتابل نیازی به نصب ندارد و تنظیمات/مدل را در `%LOCALAPPDATA%\AAVA` ذخیره می‌کند.

## پس از نصب: مسیرها

| مسیر | محتوا |
|---|---|
| `C:\Program Files\AAVA\AAVA.exe` | برنامه اصلی |
| `C:\Program Files\AAVA\_internal\` | وابستگی‌ها، Python، Qt و کتابخانه‌های CUDA/cuDNN |
| `%LOCALAPPDATA%\AAVA\settings.json` | تنظیمات کاربر |
| `%LOCALAPPDATA%\AAVA\models\` | مدل‌های گفتار دریافت‌شده (خارج از پوشه برنامه) |
| `%LOCALAPPDATA%\AAVA\tmp\` | فایل‌های موقت ضبط |
| `%LOCALAPPDATA%\AAVA\pending\` | آخرین ضبط ناموفق برای تلاش دوباره |
| `%LOCALAPPDATA%\AAVA\logs\aava.log` | گزارش رویدادهای فنی |

## برداشتن نصب (Uninstall)

از **Settings > Apps > Installed apps > AAVA > Uninstall** یا فایل `unins000.exe` در پوشه نصب استفاده کنید. حذف برنامه، **مدل‌ها و تنظیمات کاربر را پاک نمی‌کند**. برای حذف کامل داده‌ها، پس از Uninstall پوشه زیر را دستی حذف کنید:

```powershell
Remove-Item -Recurse -Force "$env:LOCALAPPDATA\AAVA"
```

اگر گزینه اجرای خودکار با ویندوز روشن بوده و برنامه را بدون Uninstall حذف می‌کنید، مقدار `AAVA` را از `HKCU\Software\Microsoft\Windows\CurrentVersion\Run` حذف کنید:

```powershell
Remove-ItemProperty -Path 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Run' -Name 'AAVA' -ErrorAction SilentlyContinue
```

## ارتقا

نسخه جدید Setup را روی نسخه قبلی اجرا کنید. تنظیمات و مدل‌های موجود در `%LOCALAPPDATA%\AAVA` حفظ می‌شوند. فایل Setup نسخه جدید را می‌توانید روی نسخه قدیمی نصب کنید؛ نیازی به حذف دستی نیست.

اگر از نسخه ۱٫۱ با مدل `large-v3-turbo` ارتقا می‌دهید، پس از اجرا بنر «گفتار سریع را دقیق‌تر کن» در پنجره اصلی مدل دقیق‌تر `large-v3` را پیشنهاد می‌دهد. با «دریافت مدل دقیق» (حدود ۲٫۹ گیگابایت) یا «فعال‌سازی دقت بالا» (اگر مدل از قبل نصب است) آن را فعال کنید. مدل توربو نیز نصب‌شده باقی می‌ماند و از تنظیمات قابل انتخاب است. جزئیات در [راه‌اندازی اولیه](FIRST_RUN_FA.md).

## گام بعدی

[راه‌اندازی اولیه و دریافت مدل](FIRST_RUN_FA.md) را ببینید.
