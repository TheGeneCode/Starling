# Starling Glossary

Shared vocabulary for this project. When in doubt, use these terms exactly as defined
here. Prices and free-tier figures live only in the README's
[What It Costs](README.md#what-it-costs), where they carry a check date.

| Term | Definition |
|---|---|
| **Article** | One `.txt` file in the input directory; the unit Starling reads, bills, and archives |
| **Input directory** | Where `read` looks for `.txt` files (`STARLING_INPUT_DIR`, default `~/Starling/input`) |
| **Output directory** | Where the generated `.wav` files are written |
| **Archive** | Where an input file is moved *after* it is successfully synthesized and logged; a failed article stays in the input directory and is retried |
| **Capture pair** | The two clipboard copies `starling capture` collects for one article — the longer becomes the body, the shorter becomes the filename |
| **Cleanup** | Everything `read` does to the text before synthesis, in order: citation removal, the pronunciation guide, numbers to words (`prepare_text` in `src/starling/reader.py`) |
| **Pronunciation guide** | The user's TOML file of `written = "spoken"` rewrites (`STARLING_PRONUNCIATIONS`) |
| **Voice name** | A full Google voice identifier, e.g. `en-US-Chirp3-HD-Aoede` |
| **Voice family** | The model generation a voice belongs to (`Chirp3-HD`, `Neural2`, `Standard`, `Studio`, `WaveNet`). Derived from the name by `starling.voices.model_family`, because `ListVoices` does not return it. **Determines the price and the free tier.** |
| **Voice mode** | `random` (a different voice per article, drawn from the pool) or `fixed` (always `STARLING_VOICE_NAME`) |
| **Voice pool** | The set of voice names `random` mode draws from; defaults to the 22 `en-US-Chirp3-HD-*` voices |
| **Chunk** | One request-sized piece of an article, at most 4,500 UTF-8 bytes (Google's limit is 5,000), split at a sentence boundary. An implementation detail — chunks are recombined into one `.wav` |
| **Character** | **Google's billing unit.** Every character of the text sent, including spaces and newlines, counted *after* cleanup. Chunks are sized in bytes; billing is in characters |
| **Free tier** | The characters Google does not charge for each calendar month, allocated **per SKU** (Standard and WaveNet share one; Neural2 and Polyglot share another) |
| **Usage log** | The append-only record at `<STARLING_HOME>/logs/usage.log`: one line per article with its character count and the running monthly total |
| **Monthly total** | Characters logged so far in the current calendar month; printed before every file and by `starling usage`. Its percentage assumes a 1,000,000-character free tier |
| **Dry run** | `starling read --dry-run` — reports what would be synthesized and billed, making no API call and needing no credentials |
| **Language code** | A BCP-47 tag such as `en-US` or `en-GB`; scopes which voices exist |
| **Service-account key** | The Google Cloud JSON credential Starling authenticates with. A secret — see [SECURITY.md](SECURITY.md) |
| **Settings file** | `~/.config/starling/.env` (`$XDG_CONFIG_HOME/starling/.env` if set), where the `STARLING_*` variables live; never read from the working directory. A source checkout reads its own `.env` instead (`load_env_file` in `src/starling/config.py`) |
| **`STARLING_HOME`** | The root the input, output, archive and log directories default under (`~/Starling`) |
| **ListVoices** | The unbilled Google API call behind `starling voices`, also used to validate configured voice names before any synthesis is charged |
| **LINEAR16** | The uncompressed audio encoding Starling requests — mono, 16-bit, 24,000 Hz — which is why output is `.wav` and not `.mp3` |
