FROM python:3.13-slim

WORKDIR /app
ENV PYTHONUNBUFFERED=1

COPY scraper/requirements.txt scraper/requirements.txt
COPY uploader/requirements.txt uploader/requirements.txt
RUN pip install --no-cache-dir -r scraper/requirements.txt -r uploader/requirements.txt

COPY scraper/scraper.py scraper/
COPY uploader/ uploader/
COPY main.py .

# `docker run -e API_KEY=... <image>` runs the job once (so does `<image> main.py`)
ENTRYPOINT ["python"]
CMD ["main.py"]
