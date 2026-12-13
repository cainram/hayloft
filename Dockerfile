# The recipe Docker follows to build Hayloft.
FROM python:3.13-slim

# ffmpeg joins picture and sound, and converts to MP3.
RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/*

# yt-dlp needs a JavaScript runtime to read YouTube's pages.
COPY --from=denoland/deno:bin /deno /usr/local/bin/deno

WORKDIR /hayloft
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app ./app
COPY extension ./extension

# yt-dlp and Deno keep small temporary files here.
ENV HOME=/tmp PYTHONUNBUFFERED=1

EXPOSE 8080
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8080"]
