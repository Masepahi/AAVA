# Test audio fixture

`fa_sample.wav` is a short synthetic Persian speech sample used only by the
automated transcription tests and the live end-to-end script.

- Voice: Microsoft neural TTS `fa-IR-FaridNeural` (generated once via `edge-tts`, 2026-12-22).
- Spoken text:

  > سلام، این یک آزمایش برای تبدیل گفتار فارسی به متن است. امروز هوا خیلی خوب است و من می‌خواهم به بازار بروم.

- Format: 16 kHz, mono, 16-bit PCM WAV, 8.83 seconds.
- It is not bundled by the installer and is not used at application runtime.
