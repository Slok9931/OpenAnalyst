# Use a local model

[Ollama](https://ollama.com) runs a model on your own computer. It is free, and no question, sample or
result leaves the machine.

1. Install Ollama from <https://ollama.com/download> and start it.
2. Start OpenAnalyst [without Docker](quickstart.md#1-start-the-app).
3. Open **Settings → Local models**. It checks that Ollama answers, suggests a model for the memory of
   the machine, gives you the download command, then tests and saves the model.

## Which model

| Model | Download | Memory | Right answers in [our benchmark](benchmarks.md) | On messy files |
|---|---|---|---|---|
| `qwen2.5-coder:1.5b` | 1.0 GB | 4 GB | 74% | 23% |
| `qwen2.5-coder:3b` | 1.9 GB | 8 GB | 80% | 44% |
| `qwen2.5-coder:7b` | 4.7 GB | 16 GB | 81% | 53% |

- Memory is what the machine should have in total, as a rough guide. A model that does not fit is swapped to disk, which is very slow and makes a laptop hot.
- The first question after a pause is slow, because Ollama loads the model again. `ollama stop <model>` frees the memory at once.
- If the backend runs in Docker, `localhost` is the container. Use `http://host.docker.internal:11434` and start Ollama with `OLLAMA_HOST=0.0.0.0`, on a network you trust: Ollama has no password.

