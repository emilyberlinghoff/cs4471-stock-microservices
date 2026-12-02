FROM python:3.12-slim
WORKDIR /srv/s2
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt requests
COPY app.py stock_returns.py registry_client.py ./
ENV PORT=5001
EXPOSE 5001
CMD ["python", "app.py"]
