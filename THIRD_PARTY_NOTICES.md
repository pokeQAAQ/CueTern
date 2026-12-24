# Third-party notices

CueTern is an independent Windows application. The Apache 2.0 license at the repository root applies to original CueTern work. Upstream code, models, data and installed runtime components keep their own terms. See the [distribution notice](NOTICE).

## Code shipped in source and the application payload

| Component | Scope and origin | Terms |
| --- | --- | --- |
| [Freefall](https://github.com/walidboulanouar/freefall/tree/1f002b4324009c5ab8632d7c0649e4be8cd14788/src/freefall) | Python runtime from revision `1f002b4`. The 111 files under `third_party/freefall` are unchanged. [File hashes](third_party/freefall-origin.json) | Copyright 2026 Freefall contributors. [MIT](licenses/Freefall-LICENSE) |
| [NVIDIA NOCA](https://github.com/NVIDIA/NOCA/tree/0807956d52a0da2664259973ceb5d1e9122dd00f) | Selected Windows semantic control files from revision `0807956`. The 27 entries in [the inventory](third_party/noca/ORIGIN.json) are unchanged. CueTern's separate integration lives under `src/integrations`. No upstream server is started. | [Apache 2.0](licenses/NVIDIA-NOCA-LICENSE), [NOTICE](licenses/NVIDIA-NOCA-NOTICE) and [upstream third-party notice](licenses/NVIDIA-NOCA-THIRD_PARTY_NOTICES.md) |

NOCA's notice refers to the [upstream dependency inventory](https://github.com/NVIDIA/NOCA/tree/0807956d52a0da2664259973ceb5d1e9122dd00f/third_party/licenses). References in the untouched upstream documents resolve against that revision. CueTern includes a subset of that project. Build verification rejects changes to the selected originals. Keep upstream notices and mark any future modified upstream files prominently.

## Downloaded model files

The setup executable contains the source and integrity manifests. It downloads weights during installation. Review the [model lock](scripts/assets.lock.json) for exact revisions, URLs, sizes and SHA-256 values.

| Component | Upstream and use | Terms |
| --- | --- | --- |
| X-ASR | [Gilgamesh-J/X-ASR](https://github.com/Gilgamesh-J/X-ASR), [sherpa-onnx conversion](https://github.com/k2-fsa/sherpa-onnx/releases/tag/asr-models). Streaming 160 ms Chinese and English transducer, INT8 | [Apache 2.0](licenses/X-ASR-LICENSE) |
| SenseVoiceSmall | [FunAudioLLM / FunASR](https://github.com/FunAudioLLM/SenseVoice), [INT8 conversion by csukuangfj](https://huggingface.co/csukuangfj/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17/tree/2365baeacb507f821a0c8120fcee3d484dba7a07). On-device second pass | [FunASR Model Open Source License Agreement](licenses/SenseVoice-MODEL_LICENSE). Preserve the model name, source and author attribution. |
| Silero VAD | [Silero Team, v6.3](https://github.com/snakers4/silero-vad/tree/v6.3), 16 kHz op15 graph | [MIT](licenses/Silero-VAD-LICENSE) |
| LocalVQE | [Richard Sherwood Palethorpe and contributors](https://github.com/localai-org/LocalVQE), [pinned acoustic echo cancellation weights](https://huggingface.co/LocalAI-io/LocalVQE/tree/29ca38495cba9d6393a92a4dd890f28dd81f758d) | [Apache 2.0](licenses/LocalVQE/licenses/localvqe.txt) |
| Text detection and recognition | [RapidOCR](https://github.com/RapidAI/RapidOCR) with [PaddleOCR](https://github.com/PaddlePaddle/PaddleOCR) models supplied by the pinned rapidocr-onnxruntime package | [RapidOCR license](licenses/RapidOCR-LICENSE), [PaddleOCR license](licenses/PaddleOCR-LICENSE) and installed package notices. |

## Installed runtimes

* The installer downloads [CPython 3.12.16 for Windows x64](https://github.com/astral-sh/python-build-standalone/releases/tag/20261215). The standalone build includes Python and third-party runtime notices in its distribution. See [the license copy](licenses/CPython-LICENSE) and [Python license and third-party terms](https://docs.python.org/3.12/license.html).
* The speech engines use [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx) under [Apache 2.0](licenses/sherpa-onnx-LICENSE).
* [Python package inventory](licenses/Runtime-packages.md) lists all pinned groups, versions, package metadata and wheel hashes. The [wheel lock](scripts/wheels.lock.json) pins every download. Wheel terms and bundled notices remain in their respective installed package folders. Some binary packages incorporate additional libraries under different terms.
* [pylocalvqe](https://pypi.org/project/pylocalvqe/0.6.3/) is MIT with bundled components under Apache 2.0, BSD and other notices. See [the wheel license collection](licenses/LocalVQE) including the [upstream build modifications](licenses/LocalVQE/licenses/localvqe-notice.txt). CueTern does not patch its binary or the models.
* Windows, .NET Framework, Windows voices and Windows UI Automation are provided by the operating system. MuMu Player, its CLI, browsers, games and account services are optional and are not redistributed.
* DeepSeek is an optional third-party online service. Supply your own API key. [Service documentation](https://api-docs.deepseek.com/) and [terms](https://cdn.deepseek.com/policies/en-US/deepseek-terms-of-use.html) apply separately.
* The optional single-player adapter uses the [RA2WEB player console](https://github.com/ra2web/ra2web.github.io/blob/main/docs/player-console-api.md) in a browser. Third-party games, names and assets belong to their respective owners. The project ships no game client, maps, recordings, or game assets. Use only services and content you are entitled to access.
* The opt-in developer capture test can invoke locally installed [FFmpeg and ffprobe](https://ffmpeg.org/) executables. They are not included in the installer or required by the desktop app.
* Development benchmarks may use [Google FLEURS](https://huggingface.co/datasets/google/fleurs), Mandarin `cmn_hans_cn`, under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Audio and transcripts are not distributed with CueTern. Only aggregate results are published.

The product name and the bird mark identify this independent project. The app icon was created for CueTern using the built-in image generation tool. See [design notes](docs/brand.md). No affiliation with Freefall, NVIDIA, Microsoft, OpenAI, NetEase, DeepSeek or other suppliers is implied.
