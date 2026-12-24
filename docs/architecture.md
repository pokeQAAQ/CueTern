# How CueTern runs

```text
WPF overlay
    │  private stdin and stdout
    ├─ Windows microphone → Silero → X-ASR → optional SenseVoiceSmall check
    │                         │           ↘ subtitles, corrections, choices
    │                         └─ speech onset interrupts execution
    └─ task state → local instructions → known app / MuMu / UIA
                    │
                    └─ optional DeepSeek visual plan
                           ↓
              target verification and action checks
                           ↓
             foreground window → observe next state
```

## Responsibilities

| Directory | Responsibility |
| --- | --- |
| `src/core` | Private stdio worker, task state, receipts, checkpoints and per-user configuration |
| `src/voice` | Capture, audio buffering, voice activity, echo cancellation, Chinese/English ASR, spoken corrections |
| `src/vision` | Windows controls, OCR, coordinate mapping, screen changes, bounded manual handoff |
| `src/agent` | Intent parser, low-risk multi-step commands, planning, automatic action checks, token accounting |
| `src/integrations` | Windows applications, MuMu, GPU telemetry and isolated NOCA provider |
| `src/ui` | .NET Framework WPF overlay, welcome screen and Windows installer |
| `third_party` | Pinned upstream runtime sources, verified during packaging |
| `scripts` | Build pipeline, integrity manifests, isolated runtime provisioning and release checks |
| `tests` | Synthetic task and IPC harnesses, optional voice and Windows control checks |

The build stages the Python modules in a single `panel` directory. Modules use absolute sibling imports in that layout. A separate helper process loads NOCA with its own dependency versions. The application does not start a local network server.

## Interrupt and response flow

The microphone runs independently of any planning job. A voice onset trips the job's interrupt signal before transcription. Each call and utterance has an identifier. Muting, cancelling and reconnecting invalidate unfinished audio. A later turn takes precedence.

Short Windows speech prompts are rendered in a separate process. Prompt text and PCM travel over anonymous pipes. A native speech engine failure leaves recognition and the task worker alive. The overlay can always show the question as text.

Only the current phrase is eligible for a secondary recognition pass, up to 24 seconds of PCM. The recognizer uses the natural tail of the utterance. If the result arrives too late, the streaming transcript remains available. Negations, ordinals and consequential actions receive additional checks. There is no continuous upload of audio.

## Action boundaries

The deterministic sequence parser accepts only a complete sequence of supported actions from the user. It does not evaluate shell commands. Each step advances from an execution receipt. Browser input must target the expected address field. A search validates its text before Enter. After an ambiguous remote response or a late window change, state is rechecked before more input.

An explicit browser query can be revised for 75 seconds in the same foreground browser window. Only the current dialogue keeps this short-lived binding. It is never restored from disk. A fresh or interrupted search checks the address field and exact value again before pressing Enter.

The model sees a compact textual goal, recent evidence and screenshots when needed. Suggestions return through the local gate. Control names, accessible roles, coordinates, screenshot changes and actual foreground identity inform checks. NOCA uses a separate process, an expiring prepared action and a verified target. An uncertain result after a semantic action does not cause an immediate duplicate pixel click.

The feature is an aid to the user. It can misidentify a target, misunderstand a command or act on an untrusted page. See [the safety notes](../SECURITY.md).

## Automatic recovery

The desktop adapter resolves upstream action assessments in order, with no human callback. A user-requested dismissal must match the foreground target. Window chrome receives a separate check. Refused actions invalidate the rest of the current batch. A new turn can handle independent steps. Partial outcomes leave the checklist unfinished.

The first targeting failure asks the planner for a different approach. A second failure can trigger a bounded help lookup. A short list of trusted application and topic pairs selects public support URLs. Only known terms and prewritten shortcuts can reach the planner. The application discards results after a focus change or interruption. A verified MuMu window can receive one Escape attempt for an explicit overlay dismissal. The next turn checks the result.
