# Print Advisor: an offline 3D printing agent on mimOE

A small AI agent that answers questions about my 3D prints: how long a print will take, when it will finish, what it will cost, and whether the slicer flagged anything. It runs **entirely on my laptop**. The model is served locally by mimOE, and the agent reads BambuStudio project files straight from disk. No cloud, no network, and my designs never leave the machine.

```
you › If I start the telescope tubes at 23:30, will it be done by 7am? What will it cost?
  → read_print_file({"project":"telescope tubes","start_time":"23:30"})
agent › Yes, if started at 23:30, the telescope tubes will finish at 00:44 the next day,
        which is before 7am. The filament cost is 0.91.
        Slicer warning: not support traditional timelapse (though this doesn't affect
        the completion time).
```

## Why this agent

mimik's pitch is device-first AI: intelligence that runs where the machines are, works offline, and keeps data local. A 3D printer workshop is a small version of that. The machine and its job files live on local hardware, and a cloud round-trip adds nothing but latency and exposure. This is the same pattern as industrial edge, just with hardware I actually own.

## How it works

```
┌──────────────┐   OpenAI chat API + tool schemas   ┌──────────────────────────┐
│   agent.py   │ ─────────────────────────────────▶ │ mimOE (localhost:8083)   │
│  agent loop  │ ◀───────────────────────────────── │ router → llama.cpp/Metal │
└──────┬───────┘    answer  or  tool_calls          │ Qwen3.5-4B (Q4_K_M)      │
       │ run requested tools                         └──────────────────────────┘
┌──────▼───────┐        ┌──────────────┐
│   tools.py   │ ─────▶ │   bambu.py   │ ─▶ BambuStudio .3mf files (local)
└──────────────┘        └──────────────┘
```

1. The user's message and the tool schemas are sent to the model through mimOE's OpenAI-compatible endpoint.
2. If the model replies with `tool_calls`, the agent runs those tools and sends the results back, each linked by `tool_call_id`.
3. Steps 1–2 repeat until the model gives a plain answer, capped at 6 steps.

| File | Role |
|---|---|
| `agent.py` | The engine: client setup, the agent loop, and the terminal chat. It knows nothing about 3D printing except its system prompt. |
| `tools.py` | The tools. A `@tool` decorator registers each function and generates its JSON schema from the function signature, so every tool is defined once. |
| `bambu.py` | Parses `.3mf` project files, which are ZIP archives. Pure Python with no AI code, so it's reusable and testable on its own. |

**Tools:** `list_recent_prints`, `read_print_file` (time, finish time, grams, cost, printer, settings, warnings), and `get_current_time`.

## Design choices

- **BYO framework: the raw `openai` SDK and a hand-written loop.** The loop is about 25 lines, and there's no framework hiding what happens. mimOE speaks the OpenAI protocol, so the only integration needed is a `base_url`. Swapping in LangChain or CrewAI later would just mean pointing their OpenAI client at the same URL.
- **The router endpoint (`/mimik-airouter/openai/v1`)** instead of the direct one. Every call is traceable in mimOE Studio, and responses carry `x-mimoe-node-id` and `x-served-by` headers. The same code would work if the model lived on another node in the mesh.
- **Qwen3.5-4B instead of the bundled SmolLM2-135M.** I tested both. SmolLM2 accepts a `tools` parameter but never produces tool calls, because its chat template has no tool support, and at 3-bit compression it can't follow instructions reliably. Qwen3.5-4B made correct tool calls (and correctly made none when no tool applied) in about 4 seconds on an M-series Mac. It's 2.7 GB at Q4_K_M.
- **Tools own the facts, the model owns the language.** In early tests the 4B model confidently invented facts, such as Mars day length. So every number comes from a tool: durations, finish times across midnight, and cost per gram are all computed in Python. The model picks tools, interprets the results, and phrases the answer.
- **Errors are returned, not raised.** A failing tool returns its error text to the model, which can recover. For example, an unknown project name leads the model to suggest the real projects.
- **Least-privilege file access.** BambuStudio's config also stores the printer's LAN access code. `list_projects()` reads only the recent-projects list.

## Run it

**Requirements:** macOS on Apple Silicon, Python 3.9+, and [mimOE Studio](https://developer.mimik.com). No printer or BambuStudio is needed: `samples/` holds one of my own designs (telescope tubes) as a sliced export and as an unsliced project.

**Where projects come from:** `$PRINTS_DIR` if set. Otherwise BambuStudio's recent projects if it's installed. Otherwise `samples/`.

1. In mimOE Studio, open **Models**, pull `unsloth/Qwen3.5-4B-GGUF` (choose `Q4_K_M`), and load it. Check it's served:
   ```bash
   curl -s -H "Authorization: Bearer 1234" http://localhost:8083/mimik-ai/openai/v1/models
   ```
2. Install and run:
   ```bash
   python3 -m venv .venv
   .venv/bin/pip install -r requirements.txt
   .venv/bin/python agent.py
   ```
3. Ask things like:
   - *What prints do I have?*
   - *If I start the telescope tubes at 23:30, will it be done by 7am?*
   - *How long will the unsliced one take?*

**Options** (environment variables):

| Variable | Default | |
|---|---|---|
| `MIMOE_MODEL` | `Qwen3.5-4B-Q4_K_M` | Any model loaded in mimOE |
| `MIMOE_BASE_URL` | router endpoint | Use `.../mimik-ai/openai/v1` to bypass the router |
| `SHOW_THINKING` | off | `1` prints the model's reasoning before each step |
| `PRINTS_DIR` | unset | A folder of `.3mf` / `.gcode.3mf` files to use, e.g. `samples` |

## What I ran into

- **Studio's bundled model backend failed to load on macOS 15.** `libmimoe-ml-genai.dylib` in Studio 1.0.39 is built for macOS 27 (`minos 27.0`) and needs `posix_spawn_file_actions_addchdir`, which macOS 15 doesn't have. Every GGUF model failed with `load_model_start failed`. The same backend version (1.38.1) in the mimOE-SE GitHub release is built for macOS 15.1 and uses `…_addchdir_np` instead. Swapping those two binaries into `~/.mimoe/extensions/backends/` fixed it.
- **Unsupported request options are silently ignored.** `response_format`, `json_schema` and `grammar` were all accepted without error but had no effect, so I don't rely on constrained output.
- **Saved projects don't keep slice results.** I assumed slicing and saving would store time and filament in the `.3mf`. Testing showed only **File › Export › Export plate sliced file** (`.gcode.3mf`) does, so I corrected the tool's guidance for unsliced files.
- **A tool that contradicted itself.** `read_print_file` rounded the duration (1h 14m) but truncated the finish time (00:43), so the model "corrected" the duration to 1h 13m. The tool now derives both from the same rounded minutes, and the system prompt tells the model to quote tool numbers exactly. Lesson: when a small model seems to get a number wrong, check whether the tool handed it inconsistent data.
- **Reasoning comes back separately.** mimOE returns Qwen's thinking in `reasoning_content`, apart from `content` and `tool_calls`. The agent can show it for debugging, and it never ends up in the answer.

## Next steps

- **Agent as a service:** expose the agent as its own OpenAI-compatible `/v1/chat/completions` endpoint, following the "decoupled from UI" pattern in mimOE's agent docs.
- **Tool approval:** add a confirmation step before any tool that acts on the printer, like agent-kit's `toolApproval` hook.
- **Vision:** project files include plate thumbnails, and Qwen3.5 accepts images with its `mmproj` encoder.
