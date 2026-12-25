# Validation notes

## Panel and installer

Run `.\scripts\check-layout.ps1` from the source checkout for offline WPF checks. This command compiles the real UI with a separate entry point. It never shows the panel, starts its worker or opens a microphone. The test sets the root DPI to 100%, 125%, 150% and 200% for light and dark palettes. The fixtures check control bounds, overlaps, contrast for text and key backgrounds, microphone levels, questions, scrolling, small work areas and keyboard access to covered controls. They use fictional data.

Add `-Render` to write PNGs into `.build/layouts/<theme>-<scale>`. Inspect text, icon edges and clipping in addition to the automatic checks. A rendered layout cannot establish which hardware is active, how an actual monitor handles scaling changes or how well speech is recognized.

The suite also advances a deterministic animation clock. It checks reversal, drag cancellation, docking at the edges, droplet separation, click targets, hidden visual layers and the path with animation disabled. To inspect frames, run `.\scripts\check-layout.ps1 -Motion bar` or `-Motion panel`. Use `-Motion all` for both. Each produces numbered PNGs at 30 frames per second under `.build/motion` in both themes, with fictional content and a generated background. The production client does not record these sequences.

On a Windows desktop, separately check a busy background under the panel, both docking edges, the settings back button and shutdown. Check that disabling transparency leaves an opaque base and that disabling animations makes the transition immediate. Restore personal preferences after a manual test.

The standard `.\scripts\test.ps1` also runs this suite. It builds an isolated installation and runs the panel with its fixture worker through `--check`. Pass `--check --dark` to that isolated client for the dark variant. To render the installer after building, run `.build\CueTern-Setup-x64.exe --preview <new-png-path>` or use `--preview-dark` with a separate path. Preview uses a placeholder install folder and writes a new image without installing.

## Application lookup and interruption checks

Run `test_field_path` and `test_field_surface` together to exercise the handoff between native controls and drawing. Hide focus, withhold the value provider, replace the search control, and expose only the search or result. Each successful fixture must enter one query and one body, post one submission, then observe new content without a provider call. A negative fixture changes focus to a protected control and must receive no text.

The duplicate-name fixtures separate one real row from a search echo, suggestion and history entry. They also cover two distinct rows, a delegated reply, a spoken ordinal, changed results, cancellation, expiry, application switches and restored history. One fixture runs the packaged Windows OCR reader against two drawn rows and passes the reply through the speech command router. It does not use a microphone. A forced redraw rejects a proposal before posting and requires fresh positioning without additional clicks.

The `test_field_surface` suite paints a fictional app in memory. Its fake Windows input backend counts body writes and button presses. Cases cover an application-owned popup, a foreign popup, a blinking caret without a native edit control, a covered footer, a wrong heading, duplicate results, existing drafts and failure indicators. The combined obstruction case must finish with one body insertion, one submit click, a newly visible outgoing bubble and zero provider calls. A second case routes pixel recognition through the packaged Windows OCR helper and local fallback while every click and text event goes to the fake input backend.

`test_field_receipt` also draws seven short strings with Microsoft YaHei in two themes at four sizes. It runs local OCR on all 56 generated examples and checks both the draft and bubble. It exercises cancellation, wrong-window and expiry checks, and verifies that a result check cannot replace a newer encrypted task. No account, microphone or live messaging window is needed. Neither suite establishes delivery to a remote service.

After `scripts/build.ps1`, run `scripts/check-fields.ps1` on a Windows desktop. The small WPF fixture must be in the foreground. If the build console lacks activation rights, select the window titled **CueTern · 本机定位自检（虚构数据）** within 45 seconds. It runs 11 checks against the built Locate.exe, including a tall editor, a password field excluded from results, a list item sharing the heading text, exact field readback and a new history row. It changes only its own sample data. No keyboard or mouse input is injected.

The separate in-memory `test_field_path` suite runs the worker, planner, control checks and executor with fictional data. On one Windows run of the 0.5.2 candidate, five full trials each completed four steps with six local actions, one simulated submission and zero model calls. Median elapsed time was 1.58 seconds, ranging from 1.53 to 1.61 seconds. There was no connection to a messaging service. This measures a controlled example, not a real application's reliability or latency.

The generated-surface trial at base seed 8520 also passed eight cases and all 19 desktop targets. Median elapsed time was 11.15 seconds. The 40 Flash requests reported 55,467 tokens in total. Those numbers describe a separate online test with generated inputs.

For short names, check two identical two-character labels beside distinct icons. Some OCR versions merge the top icon and label into one glyph. A focused read of the adjacent text must recover the omitted name, preserve row order and accept a typed answer. A longer label sharing the prefix, a clipped label and text on another row must never qualify.

`test_field_surface.NameColumns` checks 64 generated columns across light and dark themes, four sizes, four synthetic names and two kinds of list. The test requires both rows when the names match. When the top name has one additional character, only the bottom row qualifies. These are fixture results for the installed OCR engine and font.

## Planning and completion checks

Use the validation app directory produced by the test script. The editor check opens its own WPF form on the foreground desktop. The three online commands require a configured DeepSeek account and incur usage. They share generated task data and, for the desktop benchmark, generated screen images. The desktop input sink and research pages are in memory.

```powershell
.\python\python.exe -E -s -B -X utf8 panel\bench_fields.py --wpf
.\python\python.exe -E -s -B -X utf8 panel\bench_goals.py --online --seed 1231
.\python\python.exe -E -s -B -X utf8 panel\bench_goals.py --online --case 0 --seed 2013 --detour
.\python\python.exe -E -s -B -X utf8 panel\bench_research.py --online --seed 12
```

On one Windows machine the editor fixture completed eleven checks against two editors, including whitespace differences, focus changes and refusal to read password or read-only inputs. A Flash run completed four randomized desktop cases in 6.06 to 11.16 seconds each. The cases exercise venue navigation, maintenance records, an archive and a draft field. Another run began from an incorrect map and recovered. This does not establish delivery in any chat application.

In a separate text-only run the assistant opened the first three requested documents out of four, kept the readings and identified the highest value within that set. The fourth would have changed the answer. One run with seed 12 took 2.94 seconds and used four calls totaling 2,026 reported tokens. The browser fixture checks the requested destinations and verifies the answer against its generated data. Timings and model decisions vary.

## Comparing desktop choices

One paired run used the same four layouts on Windows, the same Flash alias and the same synthetic input sink. Each case checked the actual destinations, the returned code or exact draft text and completion of the checklist. The first case starts on an incorrect map. Times include model response latency. Reported token totals include reasoning once.

| Case | Seed passed to run | 0.4.0 result | 0.4.0 tokens | 0.5.0 result | 0.5.0 tokens | New time |
| --- | --- | --- | ---: | --- | ---: | ---: |
| Venue with detour | 54337 | Pass | 11,477 | Pass | 7,503 | 21.97 s |
| Maintenance log | 3914 | Fail | 1,835 | Pass | 3,259 | 10.81 s |
| Read-only archive | 803 | Pass | 8,948 | Pass | 3,305 | 11.50 s |
| Exact draft | 9435 | Pass | 6,933 | Pass | 4,992 | 16.91 s |

The four totals were 29,193 and 19,059 tokens. Elapsed time rose from 30.53 to 61.19 seconds. The unsuccessful baseline case exited early. Repeating a call can change the result and the cost. These four cases cannot establish a general success rate.

Use the following commands from the validation app directory to recreate these inputs. The command-line entry point adds eleven times the case number to the base seed.

```powershell
.\python\python.exe -E -s -B -X utf8 panel\bench_goals.py --online --case 0 --seed 54337 --detour
.\python\python.exe -E -s -B -X utf8 panel\bench_goals.py --online --case 1 --seed 3903
.\python\python.exe -E -s -B -X utf8 panel\bench_goals.py --online --case 2 --seed 781
.\python\python.exe -E -s -B -X utf8 panel\bench_goals.py --online --case 3 --seed 9402
```

## Unfamiliar interfaces

The optional **bench_surfaces.py** trial uses the configured Flash account. It sends generated images and fictitious tasks and incurs model usage. It runs the product worker with the speech transcript flag set. Audio recognition, the microphone, the real desktop and a live browser are outside the scope of this test. The search results and the browser session in the handoff case are in memory.

From the validation app directory, run the whole set with **.\python\python.exe -E -s -B -X utf8 panel\bench_surfaces.py --online --seed 8520**. Add **--case** followed by a name below to run a single case. The harness adds 13 times the zero-based case index to the seed, even for individual runs.

| Case | What the worker must do |
| --- | --- |
| practice | Use a drawn menu without native control names. Enter solo training, choose the easiest level, start and pause. |
| cards | Read a different target each round and select its matching card. Adjacent rounds can use the same slot. |
| switch | Enable one switch, leave the other unchanged and open the preview. |
| selected | Open the preview with both switches already in the requested state. |
| panels | Click the right-hand copy of a repeated caption. |
| handoff | Search once for the requested version, select the correct result and solo mode, then use the drawn menu to configure, start and pause. |
| symbols | Locate the pause icon in a shuffled player with no accessible labels. |
| section | Choose the correct one of three identical buttons by the heading above it. |

The expected path, target coordinates and final code stay with the test harness. The worker must hit each intended control, avoid unrelated input and report a code revealed only after the requested sequence. A simulated click alone cannot pass. The harness caps each task at twelve model calls. These cases exercise interface use, with no claim about winning a game or controlling arbitrary software.

One Windows run of the 0.5.1 candidate at base seed 8520 passed all eight cases and all 19 desktop targets. The handoff also followed the intended search result and selected solo mode once. Median time per task was 9.50 seconds, with a range of 4.94 to 45.73 seconds. Of 38 calls, two lacked a usage report. The others reported 47,584 tokens in total. Treat this as a lower bound and a single observation. Model outputs and network latency vary. Earlier trials exposed false repeat detection, missing icon targets and unnecessary backtracking after entering a preview.

## Single-player benchmark

This opt-in check uses real Bing results, live RA2WEB pages, a new private headless browser and a configured Flash account. It incurs API usage and downloads the website's resources in the browser. Run only with permission to use the service. The harness forbids desktop input and external application launches during the attempt. It observes the actual worker and browser. No game state, opponent or model response is supplied by the test.

```powershell
.\python\python.exe -E -s -B -X utf8 panel\bench_skirmish.py --online --record --output .\runs\match-01
```

Choose a fresh output directory. The optional `--record` mode uses locally installed FFmpeg and ffprobe on PATH. A browser screencast starts before the first search. The output reproduces elapsed time at 24 frames per second with no audio. Normal failure or cancellation removes the pending video. Only a verified win and a checked stream keep a video. The diagnostic event log is separate. Without this flag the test takes a few milestone images. No recording tools are needed by the desktop app.

A development run against version 0.87.3 on 黄金国 (2) with one easy computer, speed 6, 10,000 credits and no extra starting units reached a verified victory 570.53 seconds after submitting the text request. Ten strategic decisions and the initial outline used 8,049 reported tokens. The client accepted 278 orders. Other attempts included timeouts and defeats. This checks one supported strategy game with a public player API. It cannot establish reliable outcomes in other games or general pixel-only control.

## Public web acceptance

The offline suite includes intent boundaries, interrupted navigation, changed input, obstructed cells, cancellation and win verification. The additional online check makes real requests to Bing, the selected Python documentation result and [Nifkit](https://nifkit.com/zh/minesweeper/). It disables the cloud planner, desktop capture and Windows input backend. Browser events target the private test window. Use this opt-in check after `scripts/test.ps1`.

```powershell
$base = (Resolve-Path .\.build).Path
$name = (Get-Content "$base\validation\verified.txt" -Raw).Trim()
Push-Location "$base\validation\$name"
try {
    .\python\python.exe -E -s -B -X utf8 panel\bench_web.py --online --visible
} finally {
    Pop-Location
}
```

One Windows Edge run completed the five-step documentation task in 7.11 s. The test interrupted a solo game at 49 open cells, checked for an unchanged board after 0.5 s and finished the same tab in another 3.95 s. It verified the win caption, all 71 safe cells, zero provider calls and cleanup of the temporary profile. These timings describe one machine and one network. The test injects a pause at the job boundary. It does not measure microphone pickup. Search ranking, site layouts, random boards and network conditions can change the outcome. Pass `--skip-docs` to isolate the game and resume check.

## Long tasks and interruptions

Run these commands in the validation app directory created by the test script. The navigation benchmark launches a real headless browser against a loopback server with generated data. The default planner is deterministic. Add `--online` only to send the artificial text to the configured DeepSeek account and incur usage. The fixture allows its own random URL prefix for the life of the test. Production URL rules stay unchanged.

```powershell
.\python\python.exe -E -s -B -X utf8 panel\bench_navigate.py --deep --seed 15
.\python\python.exe -E -s -B -X utf8 panel\bench_navigate.py --plain --deep --inflight --seed 88
.\python\python.exe -E -s -B -X utf8 panel\bench_navigate.py --plain --interrupt --seed 24
```

One Flash run found the requested row 109 of 150, recovered from a broken link and read the expected identifier after 24 local scrolls. It took 7.19 seconds, five model calls and 2,495 reported tokens. In another run, the harness paused immediately after posting the preview navigation, then submitted a continuation. The planner read the expected identifier on row 125 after 28 scrolls and five calls. Both the index and preview were requested exactly once. These runs used generated web pages and simulated interruptions. Real websites and model responses vary.

## Recognition

The offline comparison uses 44 development and 44 test recordings from the Mandarin subset of [Google FLEURS](https://huggingface.co/datasets/google/fleurs/tree/70bb2e84b976b7e960aa89f1c648e09c59f894dd/data/cmn_hans_cn), under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). These are read sentences, not a microphone test or a representative sample of commands. The same clips were used while developing the recognition rules. Results are descriptive.

| Measure | Streaming X-ASR | Combined if both transcripts are ready |
| --- | ---: | ---: |
| Character edits after removing punctuation, case and spaces | 312 / 3004 | 234 / 3004 |
| Character error rate | 10.39% | 7.79% |
| Edits after additional numeric normalization | 220 / 3006 | 206 / 3006 |
| Character error rate with number forms aligned | 7.32% | 6.85% |

The second pass is optional at runtime. The benchmark waits for both transcripts. In a call a short deadline keeps the input thread free. Consequently the table is not an end-to-end live accuracy guarantee. The numeric conversion covers a subset of Mandarin integers and Chinese year digits. It deliberately leaves ambiguous forms alone.

The source harness `tests/bench_recognition.py` accepts one or more split directories containing `transcript.tsv` and mono float 16 kHz WAVs named as specified in the TSV. It does not record, play audio, send commands, upload data or require an API key. Use the [dataset preparation script](../scripts/fleurs.py) to reproduce the 44-file subsets locally.

From the repository root, run the following after `scripts/test.ps1`. The two JSON objects report the development and test partitions separately. Add the character and edit counts before computing the percentages.

```powershell
python .\scripts\fleurs.py
$base = (Resolve-Path .\.build).Path
$name = (Get-Content "$base\validation\verified.txt" -Raw).Trim()
Push-Location "$base\validation\$name"
try {
    .\python\python.exe -E -s -B -X utf8 panel\bench_recognition.py "$base\fleurs\dev" "$base\fleurs\test"
} finally {
    Pop-Location
}
```

## Screen targeting

The Windows helper [maps deskewed OCR boxes back to the original image](https://learn.microsoft.com/en-us/uwp/api/windows.media.ocr.ocrresult.textangle) before the second local crop check. On one Windows 11 machine all nine simulated targets passed the second check, with a maximum 4.1 pixel center offset. These include 1280 × 720, 1920 × 1080 and 2560 × 1440 displays, a negative monitor origin and three Chinese captions. The test uses the installed OCR engines and synthetic images. A separate 20-page simulation completed all 20 steps without a missed target.

In the validation app directory, use the commands below with the Microsoft YaHei font and Windows Chinese OCR installed. The optional NOCA test visibly opens its own test form, requires foreground focus and operates only that form. Do not add `--online` to the screen test unless you intend to share synthetic images with the configured provider and incur usage.

```powershell
.\python\python.exe -E -s -B -X utf8 panel\bench_canvas.py
.\python\python.exe -E -s -B -X utf8 panel\bench_screen.py --announcement
.\python\python.exe -E -s -B -X utf8 panel\bench_screen.py --long
.\python\python.exe -E -s -B -X utf8 panel\bench_screen.py --endurance
.\python\python.exe -E -s -B -X utf8 panel\bench_noca.py
.\python\python.exe -E -s -B -X utf8 panel\bench_scroll.py --long
```

The endurance run uses a scripted planner, synthetic screens, real OCR and an input sink. A 64-step run on one machine hit 64 targets with no misses and renewed the budget three times. It checks task continuity and target localization independently of model quality.

The optional scrolling test opens a visible WPF fixture and needs foreground focus. It uses a blank image source, rejects model calls and sends no OS mouse or keyboard input. Only the fixture can receive semantic actions. One run found row 131 of 150 with 27 NOCA scrolls, two budget extensions and one verified button activation in 24.16 seconds. Switching windows aborts this test.

## Responsiveness

A real-time replay of ten local speech fixtures on a Windows 11 laptop with an i7-12650H measured medians relative to the start and end of the voiced samples. The first comparison measured 753 ms to the first caption and 711 ms after speech to the final transcript. The revised pipeline measured 714 ms and 619 ms respectively. The onset interrupt signal moved from 88 ms to 96 ms in this run. These numbers exclude sound-device I/O, network and screen response. They vary with hardware and load. No microphone recording or personal audio is published.

## Application tests

- A clean installer run verifies Python imports, the pinned models, the voice detector and UIA provider startup.
- The WPF `--check` mode runs a 100-stage synthetic interaction script off screen. It covers the active task title, progress questions, a simulated narration echo, resumption and hang-up. Without personal test assets, the voice steps inject matching transcript events. An optional local run also tests actual audio decoding.
- Synthetic desktop tests cover multi-step browser operations, changed address fields, late interrupts, exact controls, sensitive actions and screens that change while the button stays in the same place.
- Hardware and software coverage is limited. A successful synthetic test does not establish recognition for a specific speaker, a real game session or all versions of a Windows application.

See [build and test instructions](../CONTRIBUTING.md).
