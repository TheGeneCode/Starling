# Future ideas — parking lot

**This file is for capability the app does not have yet.** Things the app has and gets *wrong*
belong in `docs/BACKLOG.md`.

## Item numbering

**Next item number: 6.**

Item numbers are permanent IDs. Do not renumber when an item ships or is dropped.

1. **Per-voice-family usage tracking.** Record which voice families each article used and show
   usage per family, since each SKU has its own free tier. The printed percentage then stops
   assuming a single 1,000,000-character allowance (this absorbs the old item 2). Possible
   follow-ups: user-set caps per family, and a preferred family with a fallback.

4. **Output file naming and a launcher shortcut.** Two small usability asks recorded without
   detail: "change local file name?" and "make shortcut?". Decide what each means before
   planning.

5. **Full macOS and Linux support.** Code gaps closed (clipboard hint, same-terminal reader, new
   terminal when there is none, macOS + Xvfb CI). Remaining: try `capture` on real macOS and
   Linux desktops:
   1. Linux X11 without `xclip`/`xsel`: `starling capture` → the install hint, exit 1, no
      traceback.
   2. Linux and macOS, from a terminal, `STARLING_CAPTURE_CONFIRM=true`: capture two
      snippets, close → the reader runs in the same terminal, the y/n prompt accepts input,
      and the shell prompt returns only after the reader exits. Ctrl-C during synthesis →
      "Interrupted." prints before the shell prompt returns.
   3. Same, started as `starling capture &` → a new terminal window opens for the reader.
   4. Started without a terminal (Linux `.desktop` with `Terminal=false`; macOS via Finder or
      `open`) → a new terminal window; on macOS the first run asks to control Terminal. Deny
      it → the "no terminal window could be opened" dialog.
   5. GNOME on Wayland with only `wl-clipboard`: watch for flicker or focus stealing while
      the window polls `wl-paste` 10×/s.
   6. macOS and Linux: the Starling icon shows on the capture window (Dock or taskbar).
   7. Terminal capture on macOS Terminal, GNOME Terminal and a Wayland session: bell and title
      update on each copy, the status line stays on one line while resizing, Enter reads in
      place.

## Dropped or shipped

- 2 — merged into 1.
- 3 — README section on never being charged: shipped in 0.2.0 as
  [Staying on the Free Tier](../README.md#staying-on-the-free-tier).
