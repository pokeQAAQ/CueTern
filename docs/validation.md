# Validation notes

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
.\python\python.exe -E -s -B -X utf8 panel\bench_noca.py
```

## Responsiveness

A real-time replay of ten local speech fixtures on a Windows 11 laptop with an i7-12650H measured medians relative to the start and end of the voiced samples. The first comparison measured 753 ms to the first caption and 711 ms after speech to the final transcript. The revised pipeline measured 714 ms and 619 ms respectively. The onset interrupt signal moved from 88 ms to 96 ms in this run. These numbers exclude sound-device I/O, network and screen response. They vary with hardware and load. No microphone recording or personal audio is published.

## Application tests

- A clean installer run verifies Python imports, the pinned models, the voice detector and UIA provider startup.
- The WPF `--check` mode runs a 92-stage synthetic interaction script off screen. Without personal test assets, the voice steps inject matching transcript events. An optional local run also tests actual audio decoding.
- Synthetic desktop tests cover multi-step browser operations, changed address fields, late interrupts, exact controls, sensitive actions and screens that change while the button stays in the same place.
- Hardware and software coverage is limited. A successful synthetic test does not establish recognition for a specific speaker, a real game session or all versions of a Windows application.

See [build and test instructions](../CONTRIBUTING.md).
