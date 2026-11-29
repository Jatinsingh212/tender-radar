# Text CAPTCHA solver API.   docker build -t captcha-solver .
#   docker run -p 127.0.0.1:8000:8000 -e API_KEY=<a long random key> captcha-solver
# Publish the port on 127.0.0.1 only: without API_KEY anyone who can reach it can use the solver (SEC-12, TD-14).
# The Tender Radar clients send the same key from CAPTCHA_API_KEY; /feedback is off without a key.
FROM python:3.11-slim
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY requirements.txt .
RUN pip install --no-cache-dir torch torchvision --index-url https://download.pytorch.org/whl/cpu \
 && pip install --no-cache-dir -r requirements.txt
COPY config.py model.py predict.py ensemble.py voting.py onnx_ensemble.py parseq_model.py onnx_solver.py tta.py server.py ./
COPY third_party ./third_party
COPY models ./models
EXPOSE 8000
HEALTHCHECK CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/health')" || exit 1
CMD ["uvicorn", "server:app", "--host", "0.0.0.0", "--port", "8000"]
