# Test audio fixture

`fa_sample.wav` is a short synthetic Persian speech sample used only by the
automated transcription tests and the live end-to-end script.

- Voice: Microsoft neural TTS `fa-IR-FaridNeural` (generated once via `edge-tts`, 2026-12-22).
- Spoken text:

  > سلام، این یک آزمایش برای تبدیل گفتار فارسی به متن است. امروز هوا خیلی خوب است و من می‌خواهم به بازار بروم.

- Format: 16 kHz, mono, 16-bit PCM WAV, 8.83 seconds.
- It is not bundled by the installer and is not used at application runtime.

`fast_fa_sample.wav` is the same style of synthetic Persian speech spoken
quickly (edge-tts rate +35%, 9.41 s, 16 kHz mono PCM):

  > سلام، امروز رفتم بازار و چند تا میوه خریدم. راستش خیلی شلوغ بود و مجبور شدم توی صف طولانی بایستم. بعدش هم سریع برگشتم خونه تا کارهام رو انجام بدم.

It backs the optional `tests/test_fast_speech.py` large-v3 vs turbo accuracy
check (enable with `AAVA_TEST_FAST_SPEECH=1`).
