FROM python:3.11-slim

WORKDIR /app

COPY parser/requirements.txt .

RUN pip install --no-cache-dir -r requirements.txt

COPY parser/ .
COPY schema.sql .

CMD ["python", "collect_products.py"]
