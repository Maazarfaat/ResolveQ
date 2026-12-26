"""Start ResolveQ FastAPI backend on port 8001."""
import uvicorn
from app.config import settings

if __name__ == "__main__":
    uvicorn.run(
        "app.main:app",
        host=settings.host,
        port=settings.backend_port,
        reload=False,
    )
