# Catalog agent demos

These HyperFrames compositions replay CLI output from recorded catalog agent runs. Each cut stands on its own. The terminal shows captured text, the reading notes explain the decision, and long responses can appear in excerpts.

| Cut | Length |
|---|---:|
| [Lookup and disambiguation](ambiguity.mp4) | 0:52 |
| [Batch addition and merge](batch-merge.mp4) | 1:18 |
| [Error and state readback](error-unchanged.mp4) | 0:42 |
| [Combined cut](combined.mp4) | 2:52 |

## Capture files

Write UTF-8 JSON files at `capture/ambiguity.json`, `capture/batch-merge.json`, and `capture/error-unchanged.json`, relative to this directory. Each file is a JSON object with one `runs` array in execution order. Put the literal invoked command in `command`, the exact displayed CLI text in `output` (including prompts, input echoes or stderr when present), and the observed numeric process exit code in `exitCode`. Give each run a unique short `id`. For an interactive session, include the ordered transcript in one `output` and use separate runs for any external verification commands. Preserve whitespace and newlines in the JSON strings. Do not include environment variable values or credentials.

```json
{
  "runs": [
    {
      "id": "cli",
      "command": "the command as invoked",
      "output": "first line from the terminal\nsecond line from the terminal\n",
      "exitCode": 0
    }
  ]
}
```

For the first cut, record an ambiguous lookup followed by the user's selection and the resulting product detail. For the second cut, record the batch and merge flow, including visible order evidence. For the third cut, record a prior state, the error, and the state read afterward. Use the same session or state file across steps that depend on prior actions.

The recorder launches the real CLI with tracing enabled and saves the sent turns alongside stdout and stderr in one transcript. Run from the repository root after configuring the provider in `.env.local`.

```powershell
.\.venv\Scripts\python demos/scripts/capture.py ambiguity --provider deepseek 'Find Cable Gland PG16. Show the ID, material, and unit price for each option.' 'The brass one. Show its product details, including ID and unit price.'
.\.venv\Scripts\python demos/scripts/capture.py batch-merge --provider deepseek 'Add 5 Cable Gland PG16 and 3 FST-HB-M12X50 to my shortlist.' 'Show my shortlist before I choose.' 'The brass one. Complete the original batch and show product IDs, quantities and total.' 'Add two more of the brass ones. Show the shortlist with product IDs, quantities and total.'
.\.venv\Scripts\python demos/scripts/capture.py error-unchanged --provider deepseek 'Add 7 CBL-GLD-PG16-BR and 3 FST-HB-M12X50 to my shortlist.' 'Show my shortlist with each product ID, quantity and total.' 'Add minus four more CBL-GLD-PG16-BR.' 'Show my shortlist again with both product IDs, quantities and total.'
```

The recorder appends `/exit` when the last reply arrives. Review new transcripts and update the excerpt line ranges and reading notes before rebuilding. A new provider run can return a different number of lines.

## Edit and render

Each `source/*.edit.json` file controls one cut. A beat gives the duration in `seconds`, the capture ID in `run`, the display copy, and optionally `lines` or `ranges` to select one-based, inclusive transcript lines. `focus` lists line numbers to accent, `command: false` omits the invocation from a beat, and `exit: true` displays the captured exit status. Omitted stretches are marked `[…]`. The shared CSS and four local fonts control the visual layout.

With Node.js 22 or newer and FFmpeg and FFprobe on `PATH`, run these commands from `demos`.

```powershell
npm install
npm run build
npm run render
```

You can set `SUDU_DEMO_NODE_MODULES` to an existing `node_modules` directory containing HyperFrames 0.9.28 and GSAP 3.15.0. The build generates editable HyperFrames projects under `.build/<cut>/`. Run `npx --no-install hyperframes preview .build/<cut>` from `demos` to open a generated project in Studio, or change the shared source and rebuild. `npm run render -- ambiguity` selects a single cut. The full render exports the three standalone cuts and `combined.mp4`. The render script checks each composition with HyperFrames before export and verifies the H.264 video and AAC track with FFprobe.

Run `npm run render -- --combine` to join the existing standalone exports. HyperFrames 0.9.28 rendered successfully on Windows using FFmpeg 8.1.1. Use `HYPERFRAMES_FFMPEG_PATH` to select that FFmpeg binary if another version is on `PATH`.

The delivered cuts read the on-screen captions using the local Microsoft Zira Desktop voice. To reproduce the narration on Windows, run `./scripts/narrate.ps1` before `npm run render -- --narrate`. If the HyperFrames video streams are already in `.build`, run `npm run render -- --mux --narrate` to remux all three and join the combined cut without rendering the picture again.
