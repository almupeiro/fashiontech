"""Start the API and the web page: python -m app

Listens on 127.0.0.1 only, so it is not reachable from other machines on the network.
"""
import uvicorn

if __name__ == "__main__":
    uvicorn.run("app.api:app", host="127.0.0.1", port=8000)
