"""`python -m seo_app` serves the API (uvicorn). Configuration comes from the environment."""
import os

import uvicorn

if __name__ == "__main__":
    uvicorn.run("seo_app.api:create_app", factory=True, host=os.environ.get("API_HOST", "0.0.0.0"),
                port=int(os.environ.get("API_PORT", "8000")), proxy_headers=True)
