from fastapi import FastAPI

app = FastAPI(title="Chief of Staff API")

@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok"}
