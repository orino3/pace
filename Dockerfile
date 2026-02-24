FROM python:3.11-slim

# Basic Python settings
ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

# Install Google Chrome and its dependencies
# The 'slim' image is based on Debian, so we use apt-get.
# We install dependencies first, then the Google repo key and source list, 
# then google-chrome-stable itself.
RUN apt-get update && apt-get install -y \
    wget \
    gnupg \
    unzip \
    --no-install-recommends \
    && wget -q -O - https://dl-ssl.google.com/linux/linux_signing_key.pub | gpg --dearmor > /etc/apt/trusted.gpg.d/google-archive.gpg \
    && sh -c 'echo "deb [arch=amd64] http://dl.google.com/linux/chrome/deb/ stable main" >> /etc/apt/sources.list.d/google.list' \
    && apt-get update \
    && apt-get install -y google-chrome-stable \
    --no-install-recommends \
    # Clean up to keep the layer small
    && rm -rf /var/lib/apt/lists/*

# Project root inside the container
WORKDIR /app

# 1) Install dependencies first (better layer caching)
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# 2) Copy the rest of your code (including src/, .env, etc.)
COPY . .

# 3) Run your module
#    Add environment variables for Chrome usage if needed (e.g., for Selenium/Puppeteer)
ENV CHROME_BIN=/usr/bin/google-chrome-stable \
    CHROME_PATH=/usr/bin/google-chrome-stable

# The default python command should be sufficient, assuming your python script 
# uses the CHROME_BIN environment variable or can find Chrome in PATH.
# Example if you need to run a browser command directly: 
# CMD ["google-chrome-stable", "--no-sandbox", "--headless", "--disable-gpu", "about:blank"]

CMD ["sh", "-c", "python -m src.main"]