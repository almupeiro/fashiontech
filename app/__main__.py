# python -m app  ->  http://127.0.0.1:8000
# Only on 127.0.0.1, so it can't be reached from other machines on the network.
import uvicorn

uvicorn.run("app.api:app", host="127.0.0.1", port=8000)
