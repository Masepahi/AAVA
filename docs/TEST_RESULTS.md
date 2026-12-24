# گزارش نتایج تست و تحویل — آوا ۱٫۳٫۰

تاریخ اجرای تست‌ها: **۲۴ دسامبر ۲۰۲۶** (UTC)
تغییر اصلی این نسخه: **بازگشت به Push-to-Talk با نگه‌داشتن Alt راست** (با مهاجرت یک‌باره تنظیمات نسخه‌های ۱٫۰ تا ۱٫۲)، **واژه‌های خاص (hotwords)** و **اصلاح زمینه‌ای «قهوه»**.

این گزارش فقط نتایج واقعاً اجراشده را ثبت می‌کند و بین تست‌های خودکار، آزمون‌های مدل واقعی و موارد اجرانشده تمایز می‌گذارد.

## ۱. محیط تست

| مورد | مقدار |
|---|---|
| سیستم‌عامل | Windows 11 Pro، نسخه 10.0.26300 (64-bit) |
| پردازنده | 13th Gen Intel Core i5-13400F — ۱۰ هسته / ۱۶ رشته |
| حافظه RAM | ۳۱٫۸ گیگابایت |
| کارت گرافیک | NVIDIA GeForce RTX 4060، ۸۱۹۲ مگابایت VRAM، درایور 621.40 |
| میکروفون | Microphone (WO Mic Device) — Windows WASAPI / DirectSound |
| Python / Qt | 3.11.9 / PySide6 Essentials 6.12.1 |
| Faster-Whisper / CTranslate2 | 1.2.1 / 4.9.4 |
| مدل‌های نصب‌شده | `large-v3` (۲٬۹۴۴٫۳ MiB)، `large-v3-turbo` (۱٬۵۴۶٫۵ MiB)، `small` (۴۶۳٫۷ MiB) |
| PyInstaller / Inno Setup | 6.22.3 / 6.4.3 |

## ۲. خلاصه نتایج نسخه ۱٫۳٫۰

| دسته | نتیجه |
|---|---|
| تست‌های غیر یکپارچه (`pytest -q -m "not integration"`) | **۳۰۶ تست، همه پاس** — ۱۰٫۱۹ ثانیه |
| تست‌های یکپارچه مدل واقعی (`pytest -q -m integration`) | **۳ تست پاس، ۱ تست اختیاری skip** — ۱۳٫۱۹ ثانیه |
| جمع تست‌های مجموعه | **۳۱۰ تست** (۳۰۶ غیر یکپارچه + ۳ یکپارچه + ۱ اختیاری گفتار سریع) |
| ساخت Frozen 1.3.0 | **پاس** — `--version` → `AAVA 1.3.0`، `FileVersion/ProductVersion = 1.3.0.0`، self-check با `ok: true` |
| مهاجرت تنظیمات در نسخه Frozen | **پاس** — `settings.json` قدیمی با `activation_mode: double_tap_esc` و بدون `settings_revision` به `hold` و `settings_revision: 2` تبدیل و ذخیره شد؛ گزارش: `keyboard_hook_started` با `activation_mode: hold` |
| اجرای Frozen مخفی (`--hidden`) | **پاس** — پس از ۱۲ ثانیه پایدار، بدون خطا، `small` روی CPU `int8` در ۱٫۰۴ ثانیه آماده شد |
| نصب‌کننده `AAVA-Setup-1.3.0.exe` | **ساخته و تست شد** — نصب کاربری بی‌صدا (`/VERYSILENT /CURRENTUSER`)، اجرای نسخه نصب‌شده به‌صورت مخفی با داده موقت، حذف کامل |
| فشردن فیزیکی میانبر و صحبت انسان | **اجرا نشد** — نیازمند چک‌لیست دستی `docs/WINDOWS_SMOKE_TEST.md` |
| تشخیص «قهوه» در گفتار کوتاه | **بهبود جزئی** — hotwords جمله‌ای در ۲ نمونه از ۴ نمونه کوتاه مؤثر بود؛ محدودیت در بخش ۵ توضیح داده شده است |

## ۳. تست‌های خودکار (غیر یکپارچه)

نتیجه واقعی:

```text
306 passed, 4 deselected in 10.19s
```

(۴ تست علامت‌خورده `integration` جداگانه اجرا شدند؛ بخش ۶.)

| فایل تست | تعداد | تغییرات/پوشش مرتبط با ۱٫۳ |
|---|---:|---|
| `tests/test_persian_normalize.py` | ۶۱ | +۱۶ تست پارامتری برای اصلاح زمینه‌ای «قهوه»: «قوه تلخ/ترکیبی/بخورم»، «فنجان قوه»، «کافه قوه»، «قحوه»، «غهوه» و دست‌نزدن به «قوه عاقله/قضائیه/مجریه» و «کوه» |
| `tests/test_settings.py` | ۱۷ | پیش‌فرض `activation_mode=hold`؛ ذخیره/بازیابی `hotwords` و `settings_revision=2`؛ مهاجرت یک‌باره از فایل‌های قدیمی (با و بدون `activation_mode` و BOM)؛ حفظ انتخاب صریح `double_tap_esc` وقتی `settings_revision=2` است؛ پاک‌سازی و محدودیت ۵۰۰ نویسه‌ای hotwords |
| `tests/test_shortcuts.py` | ۵۹ | کارخانه حالت پیش‌فرض را `HookState` (نگه‌داشتن) می‌سازد؛ چرخه قلاب واقعی ویندوز با پیش‌فرض hold شروع می‌شود و با تغییر به `double_tap_esc` و برعکس بدون خطا بازسازی می‌شود؛ در حالت نگه‌داشتن، poll فیزیکی ضبط را متوقف نمی‌کند |
| `tests/test_transcription.py` | **۳۷** (۳۴ واحد + ۳ یکپارچه) | +۲ تست: پاس شدن hotwords به‌صورت رشته به Whisper و حذف آن وقتی خالی است؛ اعمال hotwords در سرویس بدون بارگذاری مجدد مدل |
| `tests/test_controller.py` | **۴۰** | پیش‌فرض hold در PTT سرتاسری؛ تغییر حالت به `double_tap_esc` و بازگشت به hold بدون اجرای مجدد؛ +۱ تست اعمال hotwords در `apply_settings` بدون بارگذاری مجدد مدل؛ overlay و راهنمای حالت دو بار زدن اختیاری |
| `tests/test_ui.py` | **۳۱** | پنجره اصلی/تنظیمات/خوش‌آمد با پیش‌فرض hold؛ ترتیب گزینه‌های «روش استفاده» (اول نگه‌داشتن)؛ فیلد واژه‌های خاص و ذخیره آن؛ +۱ تست `AppUI` برای شروع مخفی، بستن پنجره به سامانه و نمایش overlay در حالت نگه‌داشتن وقتی پنجره پنهان است |
| `tests/test_recorder.py` | ۲۲ | بدون تغییر |
| `tests/test_text_injection.py` | ۲۴ | بدون تغییر |
| `tests/test_clipboard.py` | ۳ | بدون تغییر |
| `tests/test_single_instance.py` | ۴ | بدون تغییر |
| `tests/test_startup.py` | ۶ | بدون تغییر |
| `tests/test_app_cli.py` | ۵ | بدون تغییر |
| `tests/test_fast_speech.py` | ۱ (اختیاری) | خارج از گزینش غیر یکپارچه؛ با `integration` علامت خورده و بدون `AAVA_TEST_FAST_SPEECH=1` skip می‌شود |

## ۴. تست‌های یکپارچه مدل واقعی

```text
3 passed, 1 skipped, 306 deselected in 13.19s
```

- `test_real_model_transcribes_persian_fixture` — پاس
- `test_real_model_cpu_fallback_transcribes_persian` — پاس
- `test_real_model_transcribes_long_recording_with_pauses` — پاس (سه تکرار جمله در ضبط بلند با مکث حفظ شد)
- `tests/test_fast_speech.py` — skip شد چون `AAVA_TEST_FAST_SPEECH=1` تنظیم نشده بود؛ این تست اختیاری در نسخه ۱٫۲ اجرا و پاس شده بود و کد مسیر گفتار سریع در ۱٫۳ تغییر نکرده است (hotwords خالی رفتار قبلی را حفظ می‌کند).

## ۵. آزمون واقعی «قهوه» با Large V3 روی GPU

مدل `large-v3` در حالت `auto` روی `cuda` با `int8_float16` در ۴٫۷۶ ثانیه بارگذاری شد. نمونه‌ها با `edge-tts` از عبارت‌های فارسی ساخته شده بودند.

### ۵.۱ نمونه‌های کوتاه «یه قهوه لطفاً» (چهار نمونه با صداهای متفاوت)

خروجی واقعی Large V3 با تنظیمات فعلی موتور (`beam_size=5, best_of=5, temperature=0.0, without_timestamps=True`):

| hotwords | `coffee_short` | `short0` | `short60` | `short_dilara20` |
|---|---|---|---|---|
| بدون hotwords | یقع به لطفا | یقع به لطفان | یه تحفه لطفا | یقع به لطفا |
| «قهوه» | یقع به لطفا | یقع به لطفان | یه تحفه لطفا | یقه به لطفا |
| «یه قهوه لطفاً» | یقع به لطفاً | **یه قهوه لطفاً** | یه تحفه لطفاً | **قهوه لطفاً** |
| «قهوه کافه کاپوچینو» | یقع به لطفا | یقعه به لطفان | یه تحفه لطفا | **یه قهوه لطفا** |
| «کافه قهوه تلخ ترکیبی» | یقعه به لطفا | یقعه به لطفان | یه تحفه لطفا | یقه به لطفا |

- عبارت کوتاه «یه قهوه لطفاً» برای Large V3 همچنان دشوار است؛ hotwords جمله‌ای («یه قهوه لطفاً») در ۲ نمونه از ۴ نمونه «قهوه» را درست کرد، اما در دو نمونه دیگر خروجی همچنان اشتباه ماند.
- فقط واژه «قهوه» به‌عنوان hotword تقریباً بی‌اثر بود.
- نتیجه‌گیری صادقانه: hotwords و اصلاح زمینه‌ای شانس درستی «قهوه» را بالا می‌برند، ولی تضمین قطعی برای عبارت‌های خیلی کوتاه نیستند.

### ۵.۲ نمونه‌های بلندتر (بدون hotwords)

| نمونه | خروجی واقعی | وضعیت «قهوه» |
|---|---|---|
| `coffee_fast` | راستش امروز خیلی خسته بودم. رفتم کافه یه **قهوه** تلخ گرفتم و نشستم گوشه ای کافه. | درست |
| `coffee_mixed` | میخوام بعد از نهار یه **قهوه** ترکیبی بخورم و بعدش برم جلسه. بچه ها هم چای میخوان. | درست |
| `coffee_normal` | صبح ها یک فنجان **قهوه** ترخ می خورم و بعد می روم سر کار. | «قهوه» درست؛ «تلخ» به «ترخ» تبدیل شد |

## ۶. آزمون نسخه Frozen 1.3.0

- `AAVA.exe --version` → `AAVA 1.3.0`.
- `(Get-Item dist\AAVA\AAVA.exe).VersionInfo`: `FileVersion = 1.3.0.0`، `ProductVersion = 1.3.0.0`.
- `AAVA.exe --self-check <report>`: `ok: true`، `python 3.11.9`، `frozen: true`، `faster_whisper 1.2.1`، `ctranslate2 4.9.4`، `cuda_available: true`، `cuda_device_count: 1`، `recommended_model: large-v3`، `models.installed = [large-v3, large-v3-turbo, small]`، `input_count: 7`، `errors: []`، `elapsed_s: 0.25`.
- اجرای `AAVA.exe --data-dir <temp> --hidden` با `settings.json` قدیمی (`activation_mode: double_tap_esc`، بدون hotwords و بدون `settings_revision`) و Junction پوشه مدل‌ها:
  - فایل تنظیمات پس از شروع به `activation_mode: hold`، `hotwords: ""` و `settings_revision: 2` بازنویسی شد.
  - گزارش: `aava_starting` با `version: 1.3.0`, `frozen: true`؛ `settings_saved` با `activation_mode: hold`؛ `app_started`؛ `keyboard_hook_started` با `shortcut: right_alt, activation_mode: hold`؛ `whisper_model_ready` با `model: small, device: cpu, compute_type: int8, load_seconds: 1.04`.
  - فرآیند پس از ۱۲ ثانیه پایدار بود و هیچ خطایی ثبت نشد.

## ۷. نصب‌کننده 1.3.0

- ساخت با Inno Setup 6.4.3 و `lzma2/fast`؛ خروجی `installer\output\AAVA-Setup-1.3.0.exe`.
- نصب کاربری بی‌صدا در مسیر موقت با `/VERYSILENT /SUPPRESSMSGBOXES /NORESTART /CURRENTUSER /NOICONS /TASKS="" /DIR=<temp>`:
  - خروج نصب: `0`.
  - `(Get-Item <install>\AAVA.exe).VersionInfo`: `FileVersion = 1.3.0.0`، `ProductVersion = 1.3.0.0`؛ اجرای `--version` → `AAVA 1.3.0`.
- اجرای نسخه نصب‌شده با داده موقت (`processing_mode=cpu, model=small, activation_mode=hold, hotwords="قهوه، کافه", settings_revision=2`) و `--hidden`:
  - گزارش: `aava_starting` با `version: 1.3.0, frozen: true`؛ `app_started` با همان تنظیمات؛ `keyboard_hook_started` با `activation_mode: hold`؛ `whisper_model_ready` با `model: small, device: cpu, compute_type: int8, load_seconds: 1.05`.
  - فرآیند پس از ۱۱ ثانیه پایدار بود و خطایی ثبت نشد.
- حذف با `unins000.exe /VERYSILENT /SUPPRESSMSGBOXES /NORESTART`: خروج `0` و پوشه نصب به‌طور کامل حذف شد. پوشه مدل‌های کاربر (`%LOCALAPPDATA%\AAVA\models`) دست‌نخورده باقی ماند.

## ۸. فایل‌های خروجی و اثر انگشت

| فایل | اندازه | SHA-256 |
|---|---|---|
| `dist\AAVA\AAVA.exe` | ۱۴٬۸۷۷٬۲۲۹ بایت | `4630A3D63BEBD48775A9D69A1FA67A57716F5ED5ED88196A449650E2B7C137E4` |
| `installer\output\AAVA-Setup-1.3.0.exe` | ۱٬۳۸۰٬۳۴۶٬۱۵۷ بایت (۱٬۳۱۶٫۴۰ مگابایت) | `348CBB4D5E6A09905488022E1D25CCF71D6D528FE22A0FD37C4BF55A413345B8` |

## ۹. مواردی که نیازمند تست دستی است

| مورد | وضعیت |
|---|---|
| فشردن فیزیکی و نگه‌داشتن Alt راست روی صفحه‌کلید واقعی، صحبت و رها کردن | **اجرا نشد** — منطق با تست‌های ماشین حالت و قلاب ویندوز پوشش داده شده است |
| کار کردن نگه‌داشتن Alt راست وقتی پنجره بسته/کمینه است | منطق و شروع مخفی با تست خودکار `AppUI` پوشش داده شد؛ تأیید روی دسکتاپ واقعی در چک‌لیست دستی است |
| تشخیص «قهوه» با صدای واقعی کاربر (میکروفون WO Mic) | **اجرا نشد** — آزمون‌های بخش ۵ با نمونه‌های TTS انجام شد |
| تست میکروفون، نصب واقعی در Program Files و راه‌اندازی خودکار ویندوز | نیازمند چک‌لیست دستی `docs/WINDOWS_SMOKE_TEST.md` |
