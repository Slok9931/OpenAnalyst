# Image for model-written analysis code. Build from backend/:
#   docker build -t openanalyst-sandbox sandbox
FROM python:3.12-slim

# The only third-party libraries the code can use.
RUN pip install --no-cache-dir "numpy>=2,<3" "pandas>=2.2,<3" "pyarrow>=17" \
    "scipy>=1.14,<2" "statsmodels>=0.14,<0.15" "scikit-learn>=1.5,<2"

COPY runner.py /opt/runner.py
USER 65534:65534
WORKDIR /tmp
ENTRYPOINT ["python", "-I", "/opt/runner.py"]
