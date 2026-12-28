FROM python:3.13-slim
RUN apt-get update && apt-get install -y --no-install-recommends tzdata && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir aiohttp==3.* "pyjwt[crypto]==2.*"
WORKDIR /app
# database dei produttori (OUI) pubblicato da Wireshark
ADD https://www.wireshark.org/download/automated/data/manuf /app/manuf
RUN chmod 644 /app/manuf && mkdir -p /data /prom-sd && chown nobody /data /prom-sd
COPY *.py VERSION /app/
COPY drivers /app/drivers
COPY static /app/static
COPY lang /app/lang
USER nobody
EXPOSE 8080
CMD ["python", "-u", "/app/app.py"]
