# Product Catalog Research Agent

Find catalog products by code, name, or specification. When two products match, choose from the catalog options. Add several products in one request and read back the stored quantities and total. Search and evaluation run locally against the 63 supplied records.

## Run the assistant

Python 3.10 or 3.11 is recommended. Run these commands from the repository root.

```powershell
py -3.10 -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
Copy-Item .env.example .env.local
```

On macOS or Linux, use `python3 -m venv .venv`, `.venv/bin/python`, and `cp .env.example .env.local`.

Set `DEEPSEEK_API_KEY` in `.env.local` for the default provider. The CLI gives existing shell settings precedence, then reads `.env.local` and `.env`. It also accepts `--provider openai` or `--provider anthropic` with the corresponding credentials and a tool-capable `--model`. The values in `.env.example` show the supported configuration. Set `--trace` to see tool calls, model call durations, and usage when supplied by the provider.

The live demo flows were recorded with `deepseek-flash` using the pinned LangChain and LangGraph versions.

```powershell
.\.venv\Scripts\python -m sudu_catalog --trace
```

Try these requests in one session.

```text
Add 5 Cable Gland PG16 and 3 FST-HB-M12X50 to my shortlist.
The brass one.
Add two more of the brass ones.
Show my shortlist with product IDs, quantities and total.
Add minus four more brass glands.
Show my shortlist again.
/exit
```

The two PG16 glands differ by material. The shortlist updates once both batch lines resolve. Expected totals are MYR 13.30 after the batch and MYR 16.40 after adding two more brass glands. A missing price is shown as unpriced and excluded from the known subtotal. The shortlist is scoped to the current CLI session.

## Evaluate without provider credentials

```powershell
.\.venv\Scripts\python -m pip install -r requirements-dev.txt
.\.venv\Scripts\python -m pytest -q
.\.venv\Scripts\python -m eval.run_eval --mode baseline
.\.venv\Scripts\python -m eval.run_eval --mode v1
.\.venv\Scripts\python -m eval.run_eval --mode v2
```

Use `--output path.json` to save a new replay. The [per-query comparison](eval/RESULTS.md) links to all three evidence files. The [write-up](WRITEUP.md) explains the scoring decision, starter behavior, and state safeguards.

## Watch the demos

- [Clarify a product and retrieve its details](demos/ambiguity.mp4)
- [Resolve a batch and merge a follow-up quantity](demos/batch-merge.mp4)
- [Reject a negative quantity and read back the shortlist](demos/error-unchanged.mp4)

The [combined cut](demos/combined.mp4) covers all three flows. The [HyperFrames sources and capture instructions](demos/README.md) reproduce the edits from the recorded CLI sessions.

## Code map

| Path | Purpose |
|---|---|
| `sudu_catalog/services/` | Wrap the original catalog and rank eligible products using TF-IDF and lexical evidence. |
| `sudu_catalog/state.py` | Keep pending choices and batches, and merge shortlisted quantities by product ID. |
| `sudu_catalog/tools.py` | Expose the four required tools, validate choices and quantities, and enforce the tool response budget. |
| `sudu_catalog/agent.py` | Configure the LangChain agent, prompt, middleware, and session checkpointer. |
| `eval/` | Replay the supplied queries against the original keyword service and both hybrid configurations. |

The original `catalog/`, `data/products.json`, and `eval/queries.json` are preserved from [SuDu’s starter revision](https://github.com/aseriousco/product-catalog-kit/tree/a9a321d4316b9fcbef8e023238067de81345c207).
