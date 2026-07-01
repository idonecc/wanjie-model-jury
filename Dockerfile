FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -i https://mirrors.aliyun.com/pypi/simple/ -r requirements.txt
COPY server.py .
COPY static ./static
EXPOSE 8099
CMD ["uvicorn","server:app","--host","0.0.0.0","--port","8099"]
