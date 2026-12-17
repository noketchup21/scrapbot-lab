FROM python:3.13-slim

ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    TIKTOKEN_CACHE_DIR=/app/.tiktoken

WORKDIR /app

COPY scraper/requirements.txt scraper/requirements.txt
COPY uploader/requirements.txt uploader/requirements.txt
RUN pip install -r scraper/requirements.txt -r uploader/requirements.txt \
 && python -c "import tiktoken; tiktoken.get_encoding('o200k_base')"

COPY scraper/scraper.py scraper/
COPY uploader/*.py uploader/system_prompt.md uploader/
COPY main.py .

RUN useradd --create-home app && chown -R app /app
USER app

# `docker run -e API_KEY=... <image>` runs the job once; `<image> main.py` works too.
ENTRYPOINT ["python"]
CMD ["main.py"]
