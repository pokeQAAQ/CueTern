# Changelog

## 0.7.0 · Glass, motion and Chinese typography

- Use a blue glass swallow, a hand-drawn Chinese wordmark and a shared type scale across the panel and installer.
- Place a rounded Windows compositor backdrop behind the floating panel. Fall back to a solid base when transparency is unavailable.
- Drag the mode lens and release to switch. Cancel outside the control. The settings back button now has its own space above the switch.
- Split the call control into mute and hang-up buttons, animate the dock from its anchored edge and respond to audio levels with layered waves. Respect the Windows animation preference.
- Recalculate the overlay height when a streamed question gains answer buttons. Short choices stay visible without scrolling.
- Exercise transitions and layout at four DPI scales in both themes. Render reproducible offline previews with synthetic data.

## 0.6.0 · Voice controls and task progress

- Use the new white and mint tern in the desktop executable, panel and installer. Pick the light or dark palette at startup from Windows app preferences.
- Drag the bird to move the overlay even during a call. Call duration, work time and current step share the available space. Keep mute, task stop and hang-up separate.
- Give typed follow-ups their own row as soon as a draft starts. Show numbered choices and retain earlier answers as text. Keep completed step counts visible beside long titles.
- Use the same WPF controls for both themes. Test layout, action names, text contrast, voice levels and overflow using offline fixtures at four DPI scales.

## 0.5.4 · Continuing a lookup across window changes

- Keep the current task when a user answers a same-name question by voice or text. Recheck the window, search term and ordered list before applying a choice. A plain resume never chooses a recipient.
- Group repeated OCR readings beside one icon. Separate suggestions and history from candidate rows.
- Continue a supported lookup when Windows exposes only some controls. Switch to local screen checks without entering the name twice.
- Remove duplicate delays from bounded local checks, retain a fresh frame after local actions and relocate a rejected target once before any input. Keep the one-attempt limit on submission.

## 0.5.3 · Reading custom chat windows

- Resolve an explicit single recipient even when their name contains a media noun. Keep attachments, group broadcasts and ambiguous addressees out of the literal-message path.
- Use local recognition on supported painted search fields, result lists, headings, editors and buttons. Distinguish a main workspace from a smaller same-title utility.
- Read an interrupted draft in place. A cursor highlight or an anchored suggestion list can be moved out of the way without typing the message again.
- Check a new outgoing bubble and a cleared editor after submission. A separate read-only result check can be interrupted by voice and never replays an action.
- Exercise rendering, matching, interruptions, competing windows, failed sends and stale results with invented conversations.

## 0.5.2 · App lookup and voice follow-ups

- Keep the application, destination and short message separate. A local route checks a unique result, the active heading, a clean editor and the exact text before a single button action. It checks for new visible content afterwards.
- Reuse the same verified foreground window for up to three minutes. A new request must specify a fresh destination and body. Preserve unrelated searches and drafts.
- Reconcile repeated letters in short application commands and ask when local speech decoders hear different recipients. An ordinary close request checks the intended window and distinguishes closing from hiding.
- Repair a mislabeled search caption only with fresh local evidence. Record the execution phase, interruption source and bounded counters for troubleshooting.
- Add isolated pipeline tests and a Windows fixture that exercises the built accessibility helper with fictional data.

## 0.5.1 · Understanding unfamiliar controls

- Let the planner compare current labels, positions and discrete switch or selection states. Resolve clear ordinal requests locally. Recheck the window, state and target before input.
- Offer text on bounded, drawn buttons as candidates when accessible controls are missing. Recheck the text locally on a fresh crop. Recognize new choices that occupy a previous button's position while retaining loop protection.
- Keep setup instructions and follow-up actions across the transition from a verified solo website to its visible interface. Recheck the tab and document before resuming.
- Add opt-in Flash trials on changing, generated screens, with a simulated search and handoff to a drawn interface. These tests accept only the requested sequence and an observable final result.

### Single-player strategy

- Give Flash the current production options, prices, ranges and unlocked support buildings. Strategy can change between armor, mixed units and a ranged group as the match develops.
- Check power, prerequisites and current build options before starting a research step. Keep screening vehicles available and give the ranged group a separate target.
- Give Flash a short record of losses and the closest approach to a visible building. Long-range groups can fight along the way until a target is within reach. A force with no remaining income can advance after the danger at home clears.
- Use the client's per-target range checks and armor values. Allocate fire across visible targets and check more often while under attack.
- Add tests for different technology menus, blocked choices, firing range, targeting, interrupted supply and feedback after a failed push.

## 0.5.0 · Planning with feedback

- Give Flash more time for multi-step planning, hard choices and recovery. Offer a small set of current, named desktop controls. Check the active window, control identity, location and recent effects before proceeding.
- Keep spoken and typed corrections bound to the current task. Check for pending edits after interruptions. Continue a verified web step without searching for the entire instruction again.
- Add public, text-only research with source checks and separate usage counters for reasoning and model web tools.
- Add a single-player RA2WEB adapter with search, menu selection, model-directed economy and combat, camera tracking, regrouping, and a client outcome check. The optional development benchmark can retain a silent recording of a verified win.
- Store a bounded set of numeric counters and status codes in the existing protected recovery file. This adds no recording, screenshot or model reasoning archive.

## 0.4.0 · Plan the whole request

- Added a shared text planning step for compound desktop and public web requests. Explicit local shortcuts still work without a model. The overlay shows the goal and the current step.
- Separated search topics from instructions to select, read, compare and summarize. Ranked research tasks track distinct observed documents and keep the original result identities across navigation.
- Replaced a game-specific web entry catalog with visible link selection, title and version checks, and bounded alternative searches. Existing local tools for supported applications and the solo puzzle board remain available.
- Added local app identity matching, exact text checks on supported Windows editors and single-use handling for explicit text actions. The assistant now reports the cause of an incomplete action without repeating the input.
- Fixed interrupted planning, in-flight corrections, progress narration echo and resumption after editing. Added synthetic desktop, browser and foreground Windows editor benchmarks.

## 0.3.0 · Live task titles and longer runs

- Show a locally generated task title, current action, step and elapsed time in the compact overlay. Resume an active task after a spoken progress check while respecting explicit pauses, stops and hang-ups.
- Extend the planning window on verified progress. Recheck unfinished plans, distinguish progress reports from questions and keep completed steps through brief interruptions.
- Locate off-screen controls in Windows and scroll supported regions directly with NOCA. Check the window, control and position again after movement.
- Navigate from compact public page observations, match named targets in nested and virtualized lists, recover from failed links and check answers against visible evidence. Keep pending navigation in memory to avoid duplicate clicks.
- Add a controlled transition from web results to a requested Windows app, tests for long tasks and an isolated Edge benchmark with optional model use.

## 0.2.0 · Continuous web tasks

- Separate search terms from follow-up commands, verify ordinary results and open the requested item. Follow links, search a site, find text, scroll and read titles in a dedicated Edge or Chrome window.
- Resume after a voice interruption by checking the same tab, document and current step. Keep browser session handles out of saved tasks.
- Add local visible-clue play for one public solo Minesweeper board with explicit result checks, bounded retries and no model call per cell.
- Check live Windows search fields immediately before typing and submitting. Retry stale control locations from a new observation. Show partial progress briefly in the compact overlay.
- Add offline regression coverage and an opt-in online web benchmark.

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
