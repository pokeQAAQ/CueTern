# CueTern · 声燕

A blue swallow with a translucent folded wing appears in two sizes. The [desktop tile](../assets/cuetern.png) carries a pale, rounded glass edge. The [standalone swallow](../assets/flight.png) sits directly on the overlay. Both illustrations were made for CueTern with ImageGen. The build writes ten Windows icon sizes from 16 to 256 pixels. The two-character wordmark and the controls are original vectors in `src/ui/Glass.xaml`.

<p><img src="images/start.png" width="360" alt="Light panel ready for a voice call or typed task"> <img src="images/calling.png" width="360" alt="Dark panel receiving a spoken task"></p>

## Materials and type

The design takes cues from Apple's [materials](https://developer.apple.com/design/human-interface-guidelines/materials) and [typography](https://developer.apple.com/design/human-interface-guidelines/typography). The Windows client implements the surface in WPF. The [Windows compositor](https://learn.microsoft.com/en-us/uwp/api/windows.ui.composition.compositor.createhostbackdropbrush) supplies the live backdrop. When transparency is unavailable, the same layout uses an opaque base. Drawing the surface requires no screen capture or model calls.

Chinese text uses Noto Sans SC when available and falls back to Microsoft YaHei UI. Latin text uses the Windows Segoe family. Time readouts use tabular figures. No Apple fonts, symbols or frameworks are bundled.

## Motion

The [motion guidelines](https://developer.apple.com/design/human-interface-guidelines/motion) inform three transitions. The panel opens from its docked edge, a lens follows the mode gesture, and a single call button separates into mute and hang-up controls. The final buttons handle input during the transition. Muting keeps the task running. Stopping a task keeps the call open. Hanging up ends both.

Windows animation preferences apply to motion and touch feedback. The waveform responds to local audio levels. The [offline checks](validation.md) render fictional tasks and audio levels to show these states.
