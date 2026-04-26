FROM python:3.11-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

ENV NETOPS_SIM=1
ENV PYTHONUNBUFFERED=1
EXPOSE 7860

CMD ["python", "frontend/app.py"]
