import uvicorn, os

from src.config import DevConfig


dev_cfg = DevConfig()

if __name__ == "__main__":
    host = os.getenv("APP_HOST", "0.0.0.0") # nosec B104
    port = int(os.getenv("APP_PORT", dev_cfg.port))
    reload = os.getenv("APP_RELOAD", "0") == "1"
    uvicorn.run("src.asgi:application", host=host, port=port, headers=[("server", "Malachite")], log_level="info", reload=reload)
