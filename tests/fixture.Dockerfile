FROM python:3.12-slim
WORKDIR /fixture
COPY services/s2_returns/requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY tests/market_fixture.py ./
USER 10001:10001
CMD ["python", "market_fixture.py"]
