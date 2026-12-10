# Starling icons

> **Artwork © [Sidney Goulet](https://danedear.com), used with permission. Not covered by
> the GPL** — see [NOTICE](../../NOTICE). Forks that redistribute Starling under their own
> name must replace it.

## Files

| File | Committed | Shipped in the wheel | Role |
|---|---|---|---|
| `resources/icons/starling.png` | yes | no | Source art. 1024x1024 RGBA PNG, transparent background. |
| `src/starling/resources/starling.ico` | yes | **yes** | Generated. Window icon on Windows. |
| `src/starling/resources/starling.png` | yes | **yes** | Generated, 256x256. Window icon on macOS and Linux. |

The generated icons live inside the package, not here, so that
`importlib.resources.files("starling")` resolves them identically in an editable
development install and in an installed wheel.

## Requirements for a replacement icon

- **Format:** PNG, RGBA, transparent background.
- **Dimensions:** 1024x1024, square. Non-square input will be squashed, not letterboxed.
- **Safe area:** keep the mark inside the central ~85%. It is downscaled to 16x16, where
  edge detail disappears.
- **Contrast:** must stay legible on both light and dark Windows title bars.

## changing the icon

1. Overwrite `resources/icons/starling.png`.
2. Run `uv run python scripts/make_icon.py`.
3. Commit all three binaries. No Python source changes are required.

`make_icon.py` emits the standard Windows sizes: 16, 24, 32, 48, 64, 128, 256.
`root.iconbitmap()` requires a real multi-size `.ico`; a renamed PNG will not work.
