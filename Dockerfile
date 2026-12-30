FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONPATH=/task/environment
WORKDIR /task
COPY requirements.lock /task/requirements.lock
RUN pip install --no-cache-dir -r requirements.lock
COPY environment /task/environment
COPY db/init /task/db/init
COPY fixtures /task/fixtures
COPY instruction.md /task/instruction.md
RUN useradd --create-home --uid 10001 classroom \
    && chown -R classroom:classroom /task
USER classroom
EXPOSE 8080
CMD ["python", "-B", "-m", "app.main"]
