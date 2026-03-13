FROM registry.access.redhat.com/ubi9/ubi-minimal:latest

RUN microdnf install -y python3 python3-pip --setopt=install_weak_deps=0 && microdnf clean all

WORKDIR /app
COPY requirements.txt .
RUN pip3 install --no-cache-dir -r requirements.txt
COPY app.py .

ENV INIT_TYPE=none \
    INIT_CPU_THREADS=2 \
    INIT_RAM_MB=256 \
    INIT_DURATION=60

EXPOSE 8080
USER 1001

CMD ["python3", "app.py"]
