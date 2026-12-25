# Contributing

CueTern targets 64-bit Windows. Issues and pull requests are welcome in Chinese or English. Keep the overlay simple and provide a working keyboard path for every critical control.

## Windows interface

For changes to the overlay, settings or installer, see the project skill at `.agents/skills/cuetern-apple/SKILL.md` in the source checkout. Share the brushes and controls in `src/ui/GlassTheme.cs` and `Glass.xaml`. Include light and dark examples from `.\scripts\check-layout.ps1 -Render` when they help reviewers. For motion changes, run `.\scripts\check-layout.ps1 -Motion all` to inspect the transition frames. Use generated tasks for screenshots.

## Build

Use Windows 11 x64, PowerShell, Python 3.12, the .NET Framework 4.8 Developer Pack and a Windows 10 or 11 SDK with UnionMetadata. Build from the repository root in an ordinary user session.

```powershell
.\scripts\build.ps1 -Python python.exe
```

This compiles the WPF app, WinRT/UIA helper and setup executable into `.build`. It packages only the named source files and verifies vendor hashes. For a UI-only compile use `-AppOnly`. There is no API key requirement for building or testing.

## Reproduce a clean install and run tests

The installer supports an isolated validation directory. It downloads the pinned runtime, wheels and models without installing a desktop entry. It creates a new version folder on each invocation. The download cache can be reused. Do not point it at an existing user's installation.

```powershell
.\scripts\test.ps1 -Python python.exe
```

The built-in test path uses synthetic windows and offline commands. It does not make a cloud request or open the microphone. A subset of tests requires local WAV fixtures and is marked as skipped if absent. Use `-AudioFixtures` with a private test directory to enable those cases. The optional test set expects synthetic 16 kHz mono WAV files named `callqa`, `calltest`, `firststep`, `gg`, `interrupt`, `launcher`, `simulation`, `steer`, `testzh` and `voice2`. Never commit recordings. See [validation](docs/validation.md).

Run `python -B scripts/audit.py --build .build` after staging a complete release. The check compares the embedded payload with source files, executable inputs and hashes. For the final package, build again from a clean clone and use `scripts/test.ps1 -ReuseBuild` to test those exact bytes.

The setup program also accepts `--install "<absolute app directory>"` for an explicit unattended per-user installation. This writes the location file, registers the desktop launcher and removes the downloaded installer cache on success. Use `--verify-install` for tests to avoid changing the desktop or profile. Both modes verify the same package.

To check all downloads in an existing test install, run `python -B scripts/audit.py --build .build --cache .build/validation/.cuetern-cache`. The notice check verifies file presence. Read the actual licensing terms during release review.

## Change rules

- Put original code in `src`. Keep new runtime modules on the explicit allowlist in `scripts/package.py`. Stage tests separately.
- Keep providers, screenshots, OCR, speech and operating system actions behind narrow interfaces. A stale voice result, cancelled task or moved target must not cause a click.
- Add regression tests for missed interrupts, ambiguity, partial execution and sensitive actions. Include an example that must be rejected.
- Keep upstream sources and notices intact. For an intentional vendor change, record origin, revision, changes, prominent upstream file notices where applicable and new hashes.
- Review the license, source, binary contents and transitive dependencies of each new package or model. Update the pinned sizes and hashes.
- Do not attach secrets, unredacted screenshots, personal paths, local history or task logs to a pull request.
- Run `python scripts/audit.py` after staging the intended changes. Inspect the diff and packaged contents independently.

Contributions to original CueTern code are made under Apache License 2.0. Third-party components keep their own terms.
