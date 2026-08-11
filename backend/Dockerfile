FROM python:3.12-slim

WORKDIR /app

# ffmpeg/ffprobe: required by app/media/frame_extraction.py to sample
# still frames from downloaded videos for AI content filtering (M11).
RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
