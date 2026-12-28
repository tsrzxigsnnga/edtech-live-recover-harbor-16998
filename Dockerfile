FROM python:3.12-slim
WORKDIR /task
COPY requirements.txt /task/requirements.txt
RUN pip install --no-cache-dir -r /task/requirements.txt
COPY environment /task/environment
COPY instruction.md /task/instruction.md
ENV PYTHONPATH=/task/environment
CMD ["python", "-c", "from seed_live_rooms import generate_dataset; print(len(generate_dataset()['rooms']))"]
