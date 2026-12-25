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
| `src/integrations` | Windows applications, MuMu, GPU telemetry, public web navigation and isolated NOCA provider |
| `src/ui` | .NET Framework WPF overlay, welcome screen and Windows installer |
| `third_party` | Pinned upstream runtime sources, verified during packaging |
| `scripts` | Build pipeline, integrity manifests, isolated runtime provisioning and release checks |
| `tests` | Synthetic task and IPC harnesses, optional voice and Windows control checks |

The build stages the Python modules in a single `panel` directory. Modules use absolute sibling imports in that layout. A separate helper process loads NOCA with its own dependency versions. The application does not start a local network server.

## Interrupt and response flow

The microphone runs independently of any planning job. A voice onset trips the job's interrupt signal before transcription. Each call and utterance has an identifier. Muting, cancelling and reconnecting invalidate unfinished audio. A later turn takes precedence.

Short Windows speech prompts are rendered in a separate process. Prompt text and PCM travel over anonymous pipes. A native speech engine failure leaves recognition and the task worker alive. The overlay can always show the question as text.

Only the current phrase is eligible for a secondary recognition pass, up to 24 seconds of PCM. The recognizer uses the natural tail of the utterance. If the result arrives too late, the streaming transcript remains available. Negations, ordinals and consequential actions receive additional checks. There is no continuous upload of audio.

## From a request to a result

For a compound request, the worker derives an initial scope from the user’s own words. If available, the selected model receives a short text-only prompt with quoted spans masked. Flash may spend up to 32 seconds on an ordinary step or 45 seconds on a difficult outline. The limits include reasoning. A new instruction replaces an unfinished outline. A progress question can resume an interrupted planning request or reuse a finished outline.

The model can choose one numbered control from the current foreground window. Candidate names originate from the task and recent misses, or from OCR of the current frame. The menu may include position as a percentage of the screen and a discrete toggle or selection state. Distinct native identities let the planner distinguish equal labels by position and section. The local executor probes the target again and compares its window, name, role, identity, position and available state before input. A choice resolves to one click. It confers no permission to type, submit a form or run additional commands.

For a drawn button, a high-confidence caption inside a contrasting region is only a hint. A fresh local crop must still identify the label at that location. For an explicitly requested icon without accessible controls, OpenCV can propose centers of similar bounded shapes. The planner sees the screen and the candidate positions. A separate close-up must locate the requested icon near the chosen center, with a visible feature and no conflicting control. These checks cannot establish the meaning of every unfamiliar symbol.

The loop guard compares the page and a neighborhood around the target. In an interface that reuses a slot, a different locally observed label together with changed pixels at its center can indicate progress. Changing the proposed name alone cannot. The last four actions can carry pre-click observations of up to three settings named by the user. The next view provides evidence of any change. The browser can also pass an unfinished task to visual planning after it verifies a solo page. It checks the tab, document, address and foreground window across that transition and retains setup choices and post-launch instructions.

The official Flash endpoint has separate levels for choices, actions, plans, reviews and public research. A dedicated public question is the only channel with a search tool. It receives no screen image, active desktop prompt or browser history. Answers require source annotations or a verified passage in a returned excerpt. For recovery, short menu names are compared to the actual interface. Streaming reasoning is discarded. Provider reasoning usage is a subset of output tokens.

The outline describes a topic, target application, constraints, subgoals and an observable result. Each application name and search topic must be grounded in the user’s words. A suggested expansion of a Chinese abbreviation can corroborate a visible title. The program checks the letter order and uses the original version number. The outline supplies no URL, input payload, action permission or coordinates. Explicit shortcuts keep their local path.

For public comparisons, the browser keeps the original result identities and a short per-document record of verified excerpts. It ignores fragments and common tracking parameters when counting sources. Ranked choices can advance locally. After the last required source the model can answer directly using the excerpts. This checks provenance, coverage and numeric identifiers. The assistant can still misunderstand the text or reach an incorrect conclusion.

The desktop path uses process identity, visible controls and a fresh focus check. A supported text action can bind the current object, an ordinary writable editor and a button. Before a final action, it checks the editor a second time. If interrupted, it obtains a new binding in the same session. An issued action can only be observed on continuation. A restored task never receives the old editing capability.

After a verified back navigation, the desktop worker checks the previous heading locally against the next proposed entry. A short-lived hint can name a matching control on the current page. It never sends the old crop to the provider. The check expires after 30 seconds, a different window or a new task. It excludes entries the user explicitly requested.

Desktop planning buffers each reply. A local deadline and an HTTP read timeout share the engine's single retry before dispatch. It discards the partial reply, reports the interruption and reads the current view again. Actions from earlier turns stay in the history. A second timeout ends that attempt with a specific reason.

## Verified application actions

`app_windows` resolves a name from the current instruction against local executable metadata and signatures. An exact open can finish without asking the planner. A named close requires a single verified window. It checks the process and thread again in the foreground before posting one WM_CLOSE. It never terminates the process or chooses a save-dialog action.

For an explicit short message, `field_action` separates application, addressee and body. A fresh pair of literals may use the verified foreground window from the preceding three minutes. The window link and edit receipts expire in memory. `field_path` proposes a single action at a time through the existing executor. A result row cannot stand in for a heading. The local route checks the heading above the editor and compares the value of the focused control before submission. For a nameless editor it also checks a corresponding nearby button. A button without a runtime ID needs an independent automation ID for this route.

When Windows exposes no editors or only part of the interface, `field_surface` can take over a supported painted layout. It can check a blank focused search box, read back a completed query, or verify the editor after a result was opened. Each transition starts at the last verified step. `field_pixels` reads local OCR, desktop coordinates, owner relationships and the insertion caret. `field_layout` checks the send button boundary, toolbar or divider, and the entire ink footprint. These checks apply to a short literal and one explicit destination. They do not rely on a named service, a specific account or saved screen coordinates.

`field_choice` keeps an ordered list of verified matches for up to two minutes in the active conversation. It compares provider identifiers and positions, or icon fingerprints and positions, after reading the query again. Only an explicit ordinal, option or delegation selects a row. The top verified match is the deterministic choice for a delegation. The worker checks the conversation title independently. Restarting the worker discards the list.

The field path issues at most three bounded waits per probe. These waits already include backoff, so the brain skips its extra idle delay for this batch alone. After local input the capture gate keeps the next regularly acquired frame that started after the request. Retention alone never marks a screen change. A rejected proposal can be located again before posting. Once dispatch is attempted, the proposal is consumed. Submission has a separate one-attempt latch.

The result reader checks for strokes beside exact labels and reads the text beside remaining icons in isolation. This catches short names merged into their avatar and longer names truncated by column OCR. Square glyphs beside larger row icons are excluded from the icon count. Unreadable rows remain uncertain.

The worker keeps the pending-write lock across a delayed paint. If the same process owns an anchored suggestion list, the only additional click can land on a clear part of the original editor. A fresh, complete match is required to release the lock. After an interrupted write, a new identical instruction within 15 minutes can request this check. A saved record alone cannot initiate it.

The worker records the attempt before a submit. `field_receipt` looks for a stable, newly visible outgoing bubble, the same heading and an empty editor. A visible failure indicator disqualifies the bubble. The executor may move the pointer to reveal the footer, but cannot repeat the submit. A separate, interruptible result check inspects a visible client within one hour of the attempt. Its observation is stored separately from the original action. This is evidence of visible content only. The ordinary visual planner for other tasks may still receive the screen and instruction.

Only allowlisted phases and interruption causes and bounded numeric counters enter the recent diagnostics. Task history remains separate in the encrypted recovery file.

## Action boundaries

For single-player production the game bridge exposes a small selection of current menu choices and public rule values. Flash can select a force composition. Local checks still require an available type, positive range advantage for artillery, the right production queue and legal placement. The game client retains control of movement, damage, resource collection and victory.

At the beginning of a push the worker remembers group size and the selected target category. It updates the closest distance to a visible structure and the estimated loss in vehicle count. The next strategic decision can use this summary even after regrouping. Vehicles on the way use attack-move for distant buildings. The worker asks the client about each unit's firing range against nearby visible ground targets. It uses the public damage and armor values to estimate the effect of a volley. This helps divide fire without pulling the rest of a column into a direct attack. The client controls actual movement, firing and damage.

The web route extracts a query and the requested follow-up steps from a fresh user instruction. It starts a temporary Edge or Chrome process using inherited Windows pipes and a dedicated browser context. The worker opens its own blank target, checks the context identifier and runs fixed readers in an isolated JavaScript world. User strings reach these functions through serialized arguments. Browser controls never evaluate code returned by a model. The worker rejects non-web URLs and disables downloads in its context.

The search reader checks the actual Bing query and organic result entries. A selected link must still belong to the expected document. The site-search adapter accepts a unique, same-origin public GET search and sends only the requested query. It never submits hidden form values. The page finder selects visible body text and checks the selection. A verified window can pass a remaining instruction to the visual planner.

Each job keeps a volatile cursor with the current step, browser target and document. An interruption during navigation leaves the destination pending for observation. A fresh page identifier invalidates an earlier target. Progress survives in the encrypted task record, while the cursor expires after five minutes or when the worker exits.

For open-ended public navigation, the model receives a small selection of numbered controls, visible excerpts, site names and recent observations. A strict JSON parser accepts one action. Each link or button is matched to a fresh visible element before use. The model cannot supply a URL or a script. Search refinements use the original user query and fixed category terms. The navigator can search virtual lists, try another entry after a failed link and check answer identifiers against quotations. A dedicated game adapter is required to verify a win. A short-lived in-memory trail stores navigation attempts and observations. The local title generator never consumes this page data.

A Windows destination such as Notepad comes from a complete clause in the original request. A supported app handoff verifies the destination window and passes earlier results as untrusted data. The visual planner starts with the outstanding user instruction. Each posted input batch checks the bound foreground window.

The RA2WEB route requires an explicit user request to win a supported solo match. It uses a separate muted browser, checks the search results, selects ordinary menu controls, confirms one easy computer, and records the new document identity. A fixed bridge calls the game's [public player API](https://github.com/ra2web/ra2web.github.io/blob/main/docs/player-console-api.md) in that document. Only the supported map, two combatants and a non-allied computer opponent qualify. The observer rejects changed tabs, reloaded pages, rewound ticks and different battles.

The strategic model receives compact numeric summaries at key events. Its reply specifies production priorities, planned force size, timing and target categories. The parser rejects extra keys, scripts, duplicate keys and values outside the allowed ranges. A separate local loop checks queues, visible enemies, legal placement and ownership. It can clear a factory exit, accumulate reinforcements, regroup after losses and follow a friendly unit with the camera. It checks for interruption before issuing orders. The final report requires accepted orders, actual movement orders and a matching client victory event. A terminal screenshot or a model claim alone cannot establish success.

The solo grid adapter supports Nifkit's Chinese beginner page. It reads visible accessibility labels, checks each row and column and uses a fresh unobstructed cell center for the next reveal. The local solver combines number constraints, subset differences and bounded counting. If a guess is needed, it favors the lowest estimated risk. Success requires 71 safe cells and a visible completion message. A win request allows five attempts with a 115-second soft limit. A request for one game ends after one round.

The deterministic desktop sequence parser accepts only a complete sequence of supported actions from the user. It does not evaluate shell commands. Each step advances from an execution receipt. In a model-planned search, the worker can finish a missing Return after a successful text injection. It checks the original instruction, foreground window, focused non-secret field, Windows control identity and the exact text. An eight-second receipt expires on a conflicting action. The native helper returns only a comparison result. Moved controls are located again before a new click.

An explicit browser query can be revised for 75 seconds in the same foreground browser window. Only the current dialogue keeps this short-lived binding. It is never restored from disk. A fresh or interrupted search checks the address field and exact value again before pressing Enter.

The model sees a compact textual goal, recent evidence and screenshots when needed. Suggestions return through the local gate. Control names, accessible roles, coordinates, screenshot changes and actual foreground identity inform checks. NOCA uses a separate process, an expiring prepared action and a verified target. An uncertain result after a semantic action does not cause an immediate duplicate pixel click.

The feature is an aid to the user. It can misidentify a target, misunderstand a command or act on an untrusted page. See [the safety notes](../SECURITY.md).

## Automatic recovery

When a target is outside the viewport, a local search can use the scrollable ancestor under a point. Accessible areas expose a position and viewport size. The worker verifies the window and region, and the isolated NOCA host rechecks the runtime identifier and initial position before applying a scroll. A guarded wheel path covers supported windows without this pattern. A changed viewport discards old coordinates. A later click requires a fresh control or image match.

The planning window grows only when recent observations show new progress. The desktop path compares downsampled frames after actions and tracks distinct control and scroll receipts. The browser path tracks distinct page states reached after navigation. Waiting, model claims and short back-and-forth loops do not earn extensions. A request for progress during a call can resume the interrupted task after the spoken reply. Stop, hang-up and an explicit pause cancel that intent.

The desktop adapter resolves upstream action assessments in order, with no human callback. A user-requested dismissal must match the foreground target. Window chrome receives a separate check. Refused actions invalidate the rest of the current batch. A new turn can handle independent steps. Partial outcomes leave the checklist unfinished.

The first targeting failure asks the planner for a different approach. A second failure can trigger a bounded help lookup. A short list of trusted application and topic pairs selects public support URLs. Only known terms and prewritten shortcuts can reach the planner. The application discards results after a focus change or interruption. A verified MuMu window can receive one Escape attempt for an explicit overlay dismissal. The next turn checks the result.
