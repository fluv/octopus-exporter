FROM python:3.12-slim

WORKDIR /app
COPY octopus_exporter.py .

USER nobody:nogroup
EXPOSE 9097
CMD ["python3", "octopus_exporter.py"]
