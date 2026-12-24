# Changelog

## 0.1.1 · Hands-free actions and recovery

- Removed CueTern action confirmations, one-time approval phrases and the corresponding pending voice state.
- Kept genuine choices between ambiguous targets. Added automatic recovery for requests to repeat a command or click a button manually.
- Distinguished in-app announcements from the window close button and added directional dismissal commands.
- Added bounded first-party help lookup, cancellation on voice interruption, and a foreground-checked MuMu back action.
- Preserved stop controls, password-field checks, denied actions and partial progress accounting.

## 0.1.0 · First public preview

- Introduced CueTern, an independently maintained Windows x64 desktop overlay derived from Freefall.
- Added continuous Mandarin voice control, concurrent text input, interruption and automatic continuation after a spoken correction.
- Combined streaming X-ASR and bounded SenseVoiceSmall review with local voice detection, echo cancellation and microphone recovery.
- Added local multi-step actions, application and window verification, OCR, optional NOCA semantic control and detection of repeated action loops.
- Added optional local MuMu state, launch and targeted shutdown support, plus GPU queries.
- Added per-user encrypted credentials, resumable conversation state and a local-only first-run path.
- Added a Windows web installer, pinned downloads, dependency notices, release checks and bilingual project documentation.

See [current limitations](SECURITY.md) and [validation](docs/validation.md).
