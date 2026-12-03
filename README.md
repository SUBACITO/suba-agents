# suba-agent

Local AI coding & automation CLI powered by Ollama.

## Requirements

- Python >= 3.10
- [Ollama](https://ollama.com/) running locally with the configured model:
  ```bash
  ollama pull ornith-1.5:9b
  ```
- [uv](https://docs.astral.sh/uv/) (recommended) or `pipx`

## Install

Install directly from Git:

```bash
uv tool install git+https://github.com/<your-username>/suba-agents.git
```

Or install locally in editable mode:

```bash
uv tool install -e .
```

## Usage

```bash
# Interactive chat in current directory
suba

# One-shot prompt
suba "explain main.py"

# Choose a different Ollama model
suba -m qwen2.5-coder:7b

# Auto-approve all tool calls
suba -y

# Pipe input
git diff | suba "review this diff"
```

### Slash Commands

- `/clear` — reset conversation context
- `/compact` — summarize older messages to save context
- `/model <name>` — switch Ollama model
- `/tools` — list available tools
- `/exit` — quit
