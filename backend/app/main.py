from fastapi import FastAPI

app = FastAPI(title="OpenAnalyst API", version="0.1.0")


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "name": "OpenAnalyst"}
